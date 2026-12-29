"""What GitHub answers about a pull request, as `gh` prints it."""
import json


def comment(id, body="wrong", login="boss", team="OWNER", kind="User", **over):
    return {"id": id, "url": f"https://github.com/{id}", "body": body, "createdAt": "2026-01-01T00:00:00Z", "diffHunk": "@@",
            "authorAssociation": team, "author": {"login": login, "__typename": kind}, **over}


def thread(id, *comments, resolved=False, line=2):
    return {"id": id, "isResolved": resolved, "isOutdated": False, "path": "calc.py", "line": line, "startLine": None, "diffSide": "RIGHT",
            "comments": {"nodes": list(comments)}}


def failing(*checks, others=(), state="FAILURE"):
    """The last commit, with these checks in red: (name, link, id, when it ended). `others`, as GitHub gives them; `state`, of them all."""
    nodes = [{"name": name, "conclusion": "FAILURE", "detailsUrl": url, "id": id, "completedAt": at} for name, url, id, at in checks] + list(others)
    return {"nodes": [{"commit": {"statusCheckRollup": {"state": state, "contexts": {"totalCount": len(nodes), "nodes": nodes}}}}]}


def pull(head, threads=(), talk=(), after=None, **over):
    """One page of a pull request. `after`: where the next page of threads starts."""
    return json.dumps({"data": {"repository": {"pullRequest": {
        "title": "T", "state": "OPEN", "isDraft": False, "mergeable": "MERGEABLE", "baseRefName": "main", "reviewDecision": None, "headRefOid": head, "additions": 1, "deletions": 0,
        "commits": {"nodes": []}, "reviews": {"nodes": []}, "comments": {"nodes": list(talk)},
        "reviewThreads": {"pageInfo": {"hasNextPage": bool(after), "endCursor": after}, "nodes": list(threads)}, **over}}}})


def origin(branch, title="Fee by hand", state="OPEN", fork=False, permission="WRITE"):
    """Where a pull request comes from. Without a branch, there is no such pull request."""
    pr = branch and {"title": title, "state": state, "isCrossRepository": fork, "headRefName": branch, "baseRefName": "main"}
    return json.dumps({"data": {"repository": {"viewerPermission": permission, "pullRequest": pr}}})
