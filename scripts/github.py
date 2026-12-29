"""Reads pull requests for the board through the user's own `gh`. It only writes in `ready`, `merge` and `resolve`."""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone

URL = re.compile(r"https://([\w.-]+)/([\w.-]+)/([\w.-]+)/pull/(\d+)/?")
# A login service starts with a bare PATH.
PLACES = ["/opt/homebrew/bin", "/usr/local/bin", os.path.expanduser("~/.local/bin"), "/home/linuxbrew/.linuxbrew/bin"]
FAILED = {"FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"}
UNFINISHED = {None, "PENDING", "EXPECTED"}  # a CheckRun has no conclusion until it ends
WHO = "author{login __typename} authorAssociation"
MARK = "<!-- konstruct -->"  # ends every reply the approver posts, so it is not taken for a new comment
TEAM = {"OWNER", "MEMBER", "COLLABORATOR"}  # write access
# GitHub's own reviewer. An app's name is unique, a prefix is not: "copilot-anything" would push without asking.
COPILOT = "copilot-pull-request-reviewer"
QUERY = """query($owner:String!,$repo:String!,$number:Int!,$after:String){repository(owner:$owner,name:$repo){pullRequest(number:$number){
 title state isDraft mergeable baseRefName reviewDecision headRefOid additions deletions
 commits(last:1){nodes{commit{statusCheckRollup{state contexts(first:100){totalCount nodes{... on CheckRun{id name conclusion completedAt detailsUrl} ... on StatusContext{id context state createdAt targetUrl}}}}}}}
 reviews(last:100){nodes{id url state body submittedAt %(who)s}}
 comments(last:100){nodes{id url body createdAt %(who)s}}
 reviewThreads(first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{id isResolved isOutdated path line startLine diffSide
  comments(first:100){nodes{id url body createdAt diffHunk %(who)s}}}}}}}""" % {"who": WHO}

SUMMARY = """id state isDraft baseRefName mergeStateStatus reviewDecision commits(last:1){nodes{commit{oid tree{oid} statusCheckRollup{state}}}}
 reviewThreads(first:100){nodes{id isResolved comments(last:10){nodes{id body}}}}"""

cache, merged, counts = {}, {}, {"at": 0, "data": {}}
locks, count_lock = {}, threading.Lock()


class Unavailable(Exception):
    """kind: missing (no gh), auth, network, access or other."""
    def __init__(self, kind, detail=""):
        super().__init__(detail)
        self.kind, self.detail = kind, detail


def gh(host, *args):
    path = os.pathsep.join([os.environ.get("PATH", ""), *PLACES])
    if not (exe := shutil.which("gh", path=path)):
        raise Unavailable("missing")
    try:
        r = subprocess.run([exe, "api", "--hostname", host, *args], capture_output=True, text=True, timeout=25,
                           stdin=subprocess.DEVNULL, env={**os.environ, "PATH": path, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"})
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


def fetch(url, before):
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
    if before and before["head"] == pr["headRefOid"]:
        files = before["files"]
    else:
        pages = gh(host, f"repos/{owner}/{repo}/pulls/{number}/files?per_page=100", "--paginate", "--slurp")
        files = [{"path": f["filename"], "from": f.get("previous_filename"), "status": f["status"], "add": f["additions"],
                  "del": f["deletions"], "patch": f.get("patch")} for page in pages for f in page]
    return {
        "url": url, "name": f"{owner}/{repo}#{number}", "title": pr["title"], "state": pr["state"], "draft": pr["isDraft"],
        "conflicts": {"CONFLICTING": True, "MERGEABLE": False}.get(pr["mergeable"]), "base": pr["baseRefName"],  # None: GitHub works it out when somebody asks, and does not know yet
        "decision": pr["reviewDecision"], "head": pr["headRefOid"],
        "add": pr["additions"], "del": pr["deletions"], "checks": checks(pr), "talk": talk(pr), "files": files,
        "threads": [{"id": t["id"], "path": t["path"], "line": t["line"], "start": t["startLine"], "side": t["diffSide"],
                     "resolved": t["isResolved"], "outdated": t["isOutdated"], "comments": [said(c) for c in t["comments"]["nodes"]],
                     "hunk": t["comments"]["nodes"][0]["diffHunk"]} for t in threads if t["comments"]["nodes"]],
    }


def pull(url, fresh_for=10):
    """The whole pull request. When GitHub cannot be read, the last good copy and why."""
    if not URL.fullmatch(url or ""):
        return {"error": "access", "detail": "not a pull request URL"}
    with locks.setdefault(url, threading.Lock()):  # several tabs, one request
        old = cache.get(url)
        if old and time.monotonic() - old["read"] < fresh_for:
            return old["data"]
        try:
            data = {**fetch(url, old and old["data"]), "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "error": None}
        except Unavailable as e:
            return {**(old["data"] if old else {}), "error": e.kind, "detail": e.detail}
        cache[url] = {"data": data, "read": time.monotonic()}
        return data


def why_not(pr, checks):
    """What GitHub says against merging, or None. It lets an admin skip the rules of the branch; the board does not."""
    if pr["isDraft"]:
        return "draft"
    if checks in ("FAILURE", "ERROR"):
        return "ci_failed"
    if checks in ("PENDING", "EXPECTED"):
        return "ci_running"
    if pr["reviewDecision"] == "CHANGES_REQUESTED":
        return "changes_requested"
    if pr["mergeStateStatus"] in ("CLEAN", "HAS_HOOKS"):
        return None
    return {"DIRTY": "conflicts", "BEHIND": "behind", "BLOCKED": "rules"}.get(pr["mergeStateStatus"], "unknown")


def summary(repository):
    """What the lists and the merge need of a pull request. `last`: each unresolved thread with the last message in it that is not ours."""
    pr = repository["pullRequest"]
    last = {t["id"]: next((c["id"] for c in reversed(t["comments"]["nodes"]) if not c["body"].rstrip().endswith(MARK)), None)
            for t in pr["reviewThreads"]["nodes"] if not t["isResolved"]}
    commit = (pr["commits"]["nodes"] or [{}])[0].get("commit") or {}  # none, after a push that took them all away
    checks = (commit.get("statusCheckRollup") or {}).get("state")
    return {"state": pr["state"], "draft": pr["isDraft"], "open": len(last), "last": last,
            "merge": {"id": pr["id"], "head": commit.get("oid"), "tree": (commit.get("tree") or {}).get("oid"), "base": pr["baseRefName"],
                      "method": repository["viewerDefaultMergeMethod"], "checks": checks, "stop": why_not(pr, checks)}}


def summaries(host, prs):
    """{url: summary} of some pull requests, (url, owner, repo, number), in one request. Raises Unavailable."""
    heads = ",".join(f"$o{n}:String!,$r{n}:String!,$n{n}:Int!" for n in range(len(prs)))
    body = " ".join(f"p{n}:repository(owner:$o{n},name:$r{n}){{viewerDefaultMergeMethod pullRequest(number:$n{n}){{{SUMMARY}}}}}" for n in range(len(prs)))
    args = [x for n, (_, o, r, k) in enumerate(prs) for x in ("-f", f"o{n}={o}", "-f", f"r{n}={r}", "-F", f"n{n}={k}")]
    got = gh(host, "graphql", *args, "-f", f"query=query({heads}){{{body}}}")["data"]
    return {url: summary(got[f"p{n}"]) for n, (url, *_) in enumerate(prs) if (got.get(f"p{n}") or {}).get("pullRequest")}


def pending(urls, fresh_for=10):
    """{url: summary} of each pull request, in one request per 40. When GitHub cannot be read, the last one."""
    with count_lock:
        if time.monotonic() - counts["at"] < fresh_for and all(u in counts["data"] for u in urls):
            return counts["data"]
        hosts = {}
        for u in dict.fromkeys(urls):
            if u not in merged and (m := URL.fullmatch(u)):
                hosts.setdefault(m[1], []).append((u, *m.groups()[1:]))
        data = {**counts["data"], **merged}
        for host, prs in hosts.items():
            for i in range(0, len(prs), 40):
                try:
                    data.update(summaries(host, prs[i:i + 40]))
                except Unavailable:
                    continue  # the numbers are an extra: keep the last ones
        merged.update({u: p for u, p in data.items() if p["state"] == "MERGED"})  # a closed one can be opened again
        counts.update(at=time.monotonic(), data=data)
        return data


def look(url):
    """The summary of one pull request as it is right now. Raises Unavailable."""
    if not (m := URL.fullmatch(url or "")):
        raise Unavailable("access", "not a pull request URL")
    counts["at"] = float("-inf")  # the lists must not say something older than this
    if url not in (found := summaries(m[1], [(url, *m.groups()[1:])])):
        raise Unavailable("access")
    return found[url]


def merge(url, seen):
    """Merges a pull request as `look` saw it, the way GitHub offers it in that repository. With another commit since, GitHub refuses. Raises Unavailable."""
    try:
        gh(URL.fullmatch(url)[1], "graphql", "-f", f"id={seen['id']}", "-f", f"head={seen['head']}", "-f", f"method={seen['method']}",
           "-f", "query=mutation($id:ID!,$head:GitObjectID!,$method:PullRequestMergeMethod!){mergePullRequest(input:{pullRequestId:$id,expectedHeadOid:$head,mergeMethod:$method}){pullRequest{state}}}")
    finally:  # also after a timeout: it may be merged
        cache.pop(url, None)
        counts["at"] = float("-inf")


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


def ready(url):
    """Takes the pull request out of draft. One that is not a draft stays as it is."""
    if not (m := URL.fullmatch(url or "")):
        return {"error": "access", "detail": "not a pull request URL"}
    host, owner, repo, number = m.groups()
    try:
        got = gh(host, "graphql", "-f", f"owner={owner}", "-f", f"repo={repo}", "-F", f"number={number}",
                 "-f", "query=query($owner:String!,$repo:String!,$number:Int!){repository(owner:$owner,name:$repo){pullRequest(number:$number){id isDraft}}}")
        pr = got["data"]["repository"]["pullRequest"]
        if pr["isDraft"]:
            gh(host, "graphql", "-f", f"id={pr['id']}", "-f", "query=mutation($id:ID!){markPullRequestReadyForReview(input:{pullRequestId:$id}){pullRequest{isDraft}}}")
    except Unavailable as e:
        return {"error": e.kind, "detail": e.detail}
    cache.pop(url, None)
    with count_lock:
        if old := counts["data"].get(url):
            counts["data"] = {**counts["data"], url: {**old, "draft": False, "merge": {**old["merge"], "stop": "unknown"}}}
    return {"error": None}
