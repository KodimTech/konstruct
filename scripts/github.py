"""Reads pull requests through the user's own `gh`. It only writes in `resolve`."""
import json
import os
import re
import shutil
import subprocess

URL = re.compile(r"https://([\w.-]+)/([\w.-]+)/([\w.-]+)/pull/(\d+)/?")
# Not every session starts with the PATH of a terminal.
PLACES = ["/opt/homebrew/bin", "/usr/local/bin", os.path.expanduser("~/.local/bin"), "/home/linuxbrew/.linuxbrew/bin"]
FAILED = {"FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"}
UNFINISHED = {None, "PENDING", "EXPECTED"}  # a CheckRun has no conclusion until it ends
WHO = "author{login __typename} authorAssociation"
MARK = "<!-- konstruct -->"  # ends every reply the approver posts, so it is not taken for a new comment
TEAM = {"OWNER", "MEMBER", "COLLABORATOR"}  # write access
# GitHub's own reviewer. An app's name is unique, a prefix is not: "copilot-anything" would push without asking.
COPILOT = "copilot-pull-request-reviewer"
ENTERPRISE_KEYS = ("GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")  # `gh` sends them to any GitHub Enterprise, not only to the one that gave them
QUERY = """query($owner:String!,$repo:String!,$number:Int!,$after:String){repository(owner:$owner,name:$repo){pullRequest(number:$number){
 state mergeable baseRefName headRefOid
 commits(last:1){nodes{commit{statusCheckRollup{state contexts(first:100){totalCount nodes{... on CheckRun{id name conclusion completedAt detailsUrl} ... on StatusContext{id context state createdAt targetUrl}}}}}}}
 reviews(last:100){nodes{id url state body submittedAt %(who)s}}
 comments(last:100){nodes{id url body createdAt %(who)s}}
 reviewThreads(first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{id isResolved isOutdated path line
  comments(first:100){nodes{id url body createdAt diffHunk %(who)s}}}}}}}""" % {"who": WHO}


class Unavailable(Exception):
    """kind: missing (no gh), auth, network, access or other."""
    def __init__(self, kind, detail=""):
        super().__init__(detail)
        self.kind, self.detail = kind, detail


def gh(host, *args, without=()):
    """What `gh api` answers. `without`: the variables of this session that it does not get."""
    path = os.pathsep.join([os.environ.get("PATH", ""), *PLACES])
    if not (exe := shutil.which("gh", path=path)):
        raise Unavailable("missing")
    env = {k: v for k, v in os.environ.items() if k not in without}
    try:
        r = subprocess.run([exe, "api", "--hostname", host, *args], capture_output=True, text=True, timeout=25,
                           stdin=subprocess.DEVNULL, env={**env, "PATH": path, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"})
    except subprocess.TimeoutExpired:
        raise Unavailable("network", "timeout")
    try:
        out = json.loads(r.stdout)
    except ValueError:
        out = None
    # GraphQL answers what it can and exits 1 for the rest.
    if r.returncode == 0 or (isinstance(out, dict) and any((out.get("data") or {}).values())):
        return out
    why = r.stderr.strip()[-300:]
    low = why.lower()
    kind = ("auth" if "gh auth" in low or "401" in low or "bad credentials" in low
            else "network" if "error connecting" in low or "dial tcp" in low or "no such host" in low
            else "access" if "could not resolve to" in low or "404" in low or "403" in low else "other")
    raise Unavailable(kind, why)


def who(node):
    a = node.get("author") or {"login": "ghost", "__typename": "User"}
    bot = a["__typename"] == "Bot"  # anyone can name their account "copilot…"
    kind = "copilot" if bot and a["login"] == COPILOT else "bot" if bot else "person"
    return {"author": a["login"], "kind": kind, "team": bot or node.get("authorAssociation") in TEAM}


def said(node):
    return {"id": node["id"], "url": node["url"], "body": node["body"], "at": node.get("createdAt") or node.get("submittedAt"), **who(node)}


def talk(pr):
    """Conversation outside the code. A bot repeats its summary on every push: only the last one counts."""
    out = [said(c) for c in pr["comments"]["nodes"]]
    bots = {}
    for r in pr["reviews"]["nodes"]:
        if r["body"].strip() or r["state"] in ("APPROVED", "CHANGES_REQUESTED"):
            item = {**said(r), "review": r["state"]}
            if item["kind"] == "person":
                out.append(item)
            else:
                bots[item["author"]] = item
    return sorted([*out, *bots.values()], key=lambda x: x["at"] or "")


def checks(pr):
    roll = ((pr["commits"]["nodes"] or [{}])[0].get("commit") or {}).get("statusCheckRollup")
    if not roll:
        return None
    # `run`: the link does not tell a new run from the last one, some checks always give the same or none. The time does, when an app reuses its check.
    failed = [{"name": c.get("name") or c.get("context"), "url": c.get("detailsUrl") or c.get("targetUrl"), "run": f"{c['id']} {c.get('completedAt') or c.get('createdAt')}"}
              for c in roll["contexts"]["nodes"] if (c.get("conclusion") or c.get("state")) in FAILED]
    # With one in red the state of them all is FAILURE, also while others run. It still tells of the ones past the first 100.
    running = roll["state"] in UNFINISHED or any((c.get("conclusion") or c.get("state")) in UNFINISHED for c in roll["contexts"]["nodes"])
    return {"state": roll["state"], "running": running, "failed": failed, "total": roll["contexts"]["totalCount"]}


def fetch(url):
    host, owner, repo, number = URL.fullmatch(url).groups()
    threads, after = [], None
    while True:
        args = ["-f", f"owner={owner}", "-f", f"repo={repo}", "-F", f"number={number}", "-f", f"query={QUERY}"]
        got = gh(host, "graphql", *args, *(["-f", f"after={after}"] if after else []))
        pr = got["data"]["repository"]["pullRequest"]
        if not pr:
            raise Unavailable("access")
        threads += pr["reviewThreads"]["nodes"]
        page = pr["reviewThreads"]["pageInfo"]
        if not page["hasNextPage"]:
            break
        after = page["endCursor"]
    return {
        "state": pr["state"], "head": pr["headRefOid"], "checks": checks(pr), "talk": talk(pr),
        "conflicts": {"CONFLICTING": True, "MERGEABLE": False}.get(pr["mergeable"]), "base": pr["baseRefName"],  # None: GitHub works it out when somebody asks, and does not know yet
        "threads": [{"id": t["id"], "path": t["path"], "line": t["line"], "resolved": t["isResolved"], "outdated": t["isOutdated"],
                     "comments": [said(c) for c in t["comments"]["nodes"]], "hunk": t["comments"]["nodes"][0]["diffHunk"]} for t in threads if t["comments"]["nodes"]],
    }


def pull(url):
    """What the last commit, the threads and the conversation of a pull request say, or why GitHub cannot be read."""
    if not URL.fullmatch(url or ""):
        return {"error": "access", "detail": "not a pull request URL"}
    try:
        return {**fetch(url), "error": None}
    except Unavailable as e:
        return {"error": e.kind, "detail": e.detail}


def states(host, prs):
    """{url: {"state"}} of some pull requests, (url, owner, repo, number), in one request. Raises Unavailable.

    Nobody asked for these ones: they may be of another client than this session, whose keys their server must not get."""
    heads = ",".join(f"$o{n}:String!,$r{n}:String!,$n{n}:Int!" for n in range(len(prs)))
    body = " ".join(f"p{n}:repository(owner:$o{n},name:$r{n}){{pullRequest(number:$n{n}){{state}}}}" for n in range(len(prs)))
    args = [x for n, (_, o, r, k) in enumerate(prs) for x in ("-f", f"o{n}={o}", "-f", f"r{n}={r}", "-F", f"n{n}={k}")]
    got = (gh(host, "graphql", *args, "-f", f"query=query({heads}){{{body}}}", without=ENTERPRISE_KEYS) or {}).get("data") or {}
    return {url: got[f"p{n}"]["pullRequest"] for n, (url, *_) in enumerate(prs) if (got.get(f"p{n}") or {}).get("pullRequest")}


def pending(urls):
    """{url: {"state"}} of each pull request, in one request per 40, without the ones that GitHub does not give; and why each server did not answer."""
    hosts, found, failed = {}, {}, []
    for u in dict.fromkeys(urls):
        if m := URL.fullmatch(u):
            hosts.setdefault(m[1], []).append((u, *m.groups()[1:]))
    for host, prs in hosts.items():
        for i in range(0, len(prs), 40):
            try:
                found.update(states(host, prs[i:i + 40]))
            except Unavailable as e:
                failed.append(f"{host}: {e.kind}: {e.detail}")
    return found, failed


def address(remote):
    """(host, owner, repo) of a git remote, or None for one that is not a hosted repository."""
    m = re.fullmatch(r"(?:(?:https?|ssh)://(?:[^@/]+@)?|[^@/:]+@)([\w.-]+)(?::\d+)?[/:]([\w.-]+)/([\w.-]+?)(?:\.git)?/?", remote or "")
    return m and (re.sub(r"^github\.com-.*", "github.com", m[1]), m[2], m[3])  # people name their SSH hosts github.com-work


def canonical(url):
    """The address of a pull request without what follows it, like /files. None if it is not one."""
    m = re.match(URL.pattern.removesuffix("/?") + r"(?=$|[/?#])", url or "")
    return m and m[0]


def belongs(url, repo):
    """If a pull request is of a repository, (host, owner, repo), also when the remote keeps a name from before it moved. Raises Unavailable."""
    host, owner, name, _ = URL.fullmatch(url).groups()
    wanted = f"{owner}/{name}".lower()
    return host.lower() == repo[0].lower() and (wanted == f"{repo[1]}/{repo[2]}".lower() or wanted == gh(host, f"repos/{repo[1]}/{repo[2]}")["full_name"].lower())


def about(url, ticket, link):
    """Open pull requests of a repository, (host, owner, repo), that say they are for a ticket. Raises Unavailable."""
    host, owner, repo = url
    name = re.escape(ticket.lstrip("#"))
    word = re.compile(rf"(?<![A-Za-z0-9]){name}(?![A-Za-z0-9])", re.I)
    closes = re.compile(rf"\b(?:clos|fix|resolv|ref)\w*:?\s+\[?#?{name}(?![A-Za-z0-9])" + (rf"|{re.escape(link)}(?![A-Za-z0-9])" if link else ""), re.I)
    pages = gh(host, f"repos/{owner}/{repo}/pulls?state=open&per_page=100", "--paginate", "--slurp")
    return [{"url": p["html_url"], "title": p["title"]} for page in pages for p in page
            if word.search(p["head"]["ref"]) or word.search(p["title"]) or closes.search(p.get("body") or "")]


def origin(url):
    """What it takes to work on somebody's pull request. Raises Unavailable."""
    host, owner, repo, number = URL.fullmatch(url).groups()
    got = gh(host, "graphql", "-f", f"owner={owner}", "-f", f"repo={repo}", "-F", f"number={number}",
             "-f", "query=query($owner:String!,$repo:String!,$number:Int!){repository(owner:$owner,name:$repo){viewerPermission pullRequest(number:$number){title state isCrossRepository headRefName baseRefName}}}")
    found = got["data"]["repository"]
    pr = found["pullRequest"]
    if not pr:
        raise Unavailable("access")
    return {"title": pr["title"], "state": pr["state"], "fork": pr["isCrossRepository"], "branch": pr["headRefName"], "base": pr["baseRefName"],
            "can_push": found["viewerPermission"] in ("ADMIN", "MAINTAIN", "WRITE")}


def resolve(url, thread):
    """Closes one review thread. Raises Unavailable."""
    host = URL.fullmatch(url)[1]
    gh(host, "graphql", "-f", f"id={thread}", "-f", "query=mutation($id:ID!){resolveReviewThread(input:{threadId:$id}){thread{isResolved}}}")
