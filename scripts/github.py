"""Reads pull requests for the board through the user's own `gh`. Its only write is `ready`."""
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
WHO = "author{login __typename} authorAssociation"
TEAM = {"OWNER", "MEMBER", "COLLABORATOR"}  # write access
QUERY = """query($owner:String!,$repo:String!,$number:Int!,$after:String){repository(owner:$owner,name:$repo){pullRequest(number:$number){
 title state isDraft mergeable reviewDecision headRefOid additions deletions
 commits(last:1){nodes{commit{statusCheckRollup{state contexts(first:100){totalCount nodes{... on CheckRun{name conclusion} ... on StatusContext{context state}}}}}}}
 reviews(last:100){nodes{id url state body submittedAt %(who)s}}
 comments(last:100){nodes{id url body createdAt %(who)s}}
 reviewThreads(first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{id isResolved isOutdated path line startLine diffSide
  comments(first:100){nodes{id url body createdAt diffHunk %(who)s}}}}}}}""" % {"who": WHO}

cache, closed, counts = {}, {}, {"at": 0, "data": {}}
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
    kind = "copilot" if bot and a["login"].lower().startswith("copilot") else "bot" if bot else "person"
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
    failed = [c.get("name") or c.get("context") for c in roll["contexts"]["nodes"] if (c.get("conclusion") or c.get("state")) in FAILED]
    return {"state": roll["state"], "failed": failed, "total": roll["contexts"]["totalCount"]}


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
        "conflicts": pr["mergeable"] == "CONFLICTING", "decision": pr["reviewDecision"], "head": pr["headRefOid"],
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


def pending(urls, fresh_for=60):
    """{url: {state, draft, open}} with the unresolved threads of each pull request, in one request per 40."""
    with count_lock:
        if time.monotonic() - counts["at"] < fresh_for and all(u in counts["data"] for u in urls):
            return counts["data"]
        hosts = {}
        for u in dict.fromkeys(urls):
            if u not in closed and (m := URL.fullmatch(u)):
                hosts.setdefault(m[1], []).append((u, *m.groups()[1:]))
        data = {**counts["data"], **closed}
        for host, prs in hosts.items():
            for i in range(0, len(prs), 40):
                some = prs[i:i + 40]
                heads = ",".join(f"$o{n}:String!,$r{n}:String!,$n{n}:Int!" for n in range(len(some)))
                body = " ".join(f"p{n}:repository(owner:$o{n},name:$r{n}){{pullRequest(number:$n{n}){{state isDraft reviewThreads(first:100){{nodes{{isResolved}}}}}}}}"
                                for n in range(len(some)))
                args = [x for n, (_, o, r, k) in enumerate(some) for x in ("-f", f"o{n}={o}", "-f", f"r{n}={r}", "-F", f"n{n}={k}")]
                try:
                    got = gh(host, "graphql", *args, "-f", f"query=query({heads}){{{body}}}")["data"]
                except Unavailable:
                    continue  # the numbers are an extra: keep the last ones
                for n, (u, *_) in enumerate(some):
                    if pr := (got.get(f"p{n}") or {}).get("pullRequest"):
                        data[u] = {"state": pr["state"], "draft": pr["isDraft"], "open": sum(not t["isResolved"] for t in pr["reviewThreads"]["nodes"])}
                        if pr["state"] != "OPEN":
                            closed[u] = data[u]
        counts.update(at=time.monotonic(), data=data)
        return data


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
            counts["data"] = {**counts["data"], url: {**old, "draft": False}}
    return {"error": None}
