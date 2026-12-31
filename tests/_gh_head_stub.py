import gh_port


class FakeGhHead:
    def __init__(self, heads, state="OPEN"):
        self.heads = dict(heads or {})
        self.state = state
        self.calls = []

    def pr_head(self, ref, repo=""):
        self.calls.append((str(ref), str(repo or "")))
        key = (str(ref), str(repo or ""))
        if key in self.heads:
            sha = self.heads[key]
        elif str(ref) in self.heads:
            sha = self.heads[str(ref)]
        else:
            raise RuntimeError(
                f"FakeGhHead: PR {ref!r} (repo={repo!r}) の head を用意していません")
        return {"headRefOid": sha, "state": self.state,
                "url": f"https://github.com/{repo or 'o/r'}/pull/{ref}"}

    def repo_slug(self) -> str:
        return ""

    def __getattr__(self, name):
        raise AttributeError(
            f"FakeGhHead は {name} を実装していません (pr_head だけの stub です)")


def install(monkeypatch, heads, state="OPEN"):
    fake = FakeGhHead(heads, state=state)
    monkeypatch.setattr(gh_port, "_adapter", fake, raising=False)
    return fake
