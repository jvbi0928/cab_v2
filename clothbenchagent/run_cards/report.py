from pathlib import Path

from .collect import collect_run_card, collect_run_card_links, collect_run_cards
from .fields import RUN_CARD_FIELDS, RUN_CARD_LINK_FIELDS
from .render import html_card, markdown_card
from ..utils import ensure_dir, write_csv, write_json, write_text


def write_run_card(run_dir, combo_id=None):
    run_dir = Path(run_dir)
    out = ensure_dir(run_dir / "run_cards")
    cards = collect_run_cards(run_dir, combo_id=combo_id)
    all_links = []
    outputs = []
    for card in cards:
        links = collect_run_card_links(run_dir, card)
        all_links.extend(links)
        stem = card["run_card_id"]
        json_path = out / "{}.json".format(stem)
        md_path = out / "{}.md".format(stem)
        html_path = out / "{}.html".format(stem)
        links_path = out / "run_card_links_{}_{}_{}.csv".format(card["solver"], card["case_slug"], card["combo_id"]).replace("/", "_").replace(" ", "_")
        write_json(json_path, card)
        write_text(md_path, markdown_card(card, links))
        write_text(html_path, html_card(card, links))
        write_csv(links_path, RUN_CARD_LINK_FIELDS, links)
        outputs.append({"card": card, "json": json_path, "md": md_path, "html": html_path, "links": links_path})
    write_csv(out / "run_card_summary.csv", RUN_CARD_FIELDS, cards)
    write_csv(out / "run_card_artifact_links.csv", RUN_CARD_LINK_FIELDS, all_links)
    return {"run_cards_dir": out, "cards": cards, "links": all_links, "outputs": outputs}
