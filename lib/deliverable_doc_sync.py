from __future__ import annotations

import deliverable_map as _dm
import occupation as _occ
from commands_shared import get_store, rewrite_document_body

APPLICATION_MAP_DOC_ID = "application-map"

_GENERATED_BANNER = (
    "> ⚙ **この文書は自動生成です（手編集禁止）。** 成果ログ "
    "(deliverable-changelog) の active エントリを category で要約した導出物で、"
    "`beacon deliverable add` / `beacon deliverable retire` / "
    "`beacon deliverable supersede` の度に再生成されます。手で書き換えても次の記帳で"
    "上書きされます。地図を変えるには成果ログ側 (`beacon deliverable ...`) を操作して"
    "ください。\n"
)


def build_application_map_body(data: dict) -> str:
    return _GENERATED_BANNER + "\n" + _dm.render_map(data, profession="dev")


def sync_application_map(data: dict) -> bool:
    if _occ.resolve_profession(data) != "dev":
        return False
    if not get_store().get_document(APPLICATION_MAP_DOC_ID):
        return False
    return rewrite_document_body(APPLICATION_MAP_DOC_ID,
                                 build_application_map_body(data))
