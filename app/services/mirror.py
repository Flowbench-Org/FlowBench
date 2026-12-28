"""中国大陆镜像源（Gitee）地址与开关读取。"""
from __future__ import annotations

GITEE_REPO = "flowbench-org/flowbench"
GITEE_BRANCH = "master"
GITEE_REPO_URL = f"https://gitee.com/{GITEE_REPO}"
GITEE_RELEASES_URL = f"{GITEE_REPO_URL}/releases"
GITEE_LATEST_RELEASE_URL = f"{GITEE_RELEASES_URL}/latest"
GITEE_RELEASES_API = f"https://gitee.com/api/v5/repos/{GITEE_REPO}/releases"
GITEE_LATEST_RELEASE_API = f"{GITEE_RELEASES_API}/latest"
GITEE_TAGS_API = f"https://gitee.com/api/v5/repos/{GITEE_REPO}/tags"
GITEE_INDEX_API = (
    f"https://gitee.com/api/v5/repos/{GITEE_REPO}/contents/marketplace/plugins-index.json"
    f"?ref={GITEE_BRANCH}"
)
GITEE_INDEX_RAW = f"{GITEE_REPO_URL}/raw/{GITEE_BRANCH}/marketplace/plugins-index.json"
GITEE_RAW_PLUGIN_BASE = f"{GITEE_REPO_URL}/raw/{GITEE_BRANCH}/marketplace/"
GITEE_ANDROID_URL = "https://gitee.com/flowbench-org/flowbench-android"


def use_china_mirror() -> bool:
    """返回当前是否启用了中国大陆镜像（Gitee）。"""
    try:
        from app.services.settings import settings
        return bool(settings.china_mirror)
    except Exception:
        return False
