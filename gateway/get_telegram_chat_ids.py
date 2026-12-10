#!/usr/bin/env python3
"""list telegram chat ids from bot getUpdates"""

import argparse
import os
import sys
import requests
import yaml

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG = os.path.join(BASE_DIR, "config.yaml")


def resolve_bot_token(cli_token: str | None, config_path: str) -> str:
    if cli_token and cli_token.strip():
        return cli_token.strip()
    env_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if env_token:
        return env_token
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        return str(cfg.get("telegram", {}).get("bot_token", "")).strip()
    return ""


def extract_chats(updates: list[dict]) -> dict[str, dict]:
    chats: dict[str, dict] = {}
    for upd in updates:
        for key in ("message", "edited_message", "channel_post", "my_chat_member"):
            container = upd.get(key)
            if not isinstance(container, dict):
                continue
            chat = container.get("chat")
            if not isinstance(chat, dict) or "id" not in chat:
                continue
            cid = str(chat["id"])
            ctype = str(chat.get("type", "unknown"))
            title = str(chat.get("title", "")).strip()
            if not title:
                first = str(chat.get("first_name", "")).strip()
                last = str(chat.get("last_name", "")).strip()
                full_name = f"{first} {last}".strip()
                username = str(chat.get("username", "")).strip()
                if full_name and username:
                    title = f"{full_name} (@{username})"
                elif username:
                    title = f"@{username}"
                else:
                    title = full_name or "(no name)"
            chats[cid] = {"id": cid, "type": ctype, "label": title}
    return chats


def main() -> int:
    parser = argparse.ArgumentParser(description="list telegram chat ids from bot getUpdates")
    parser.add_argument("--token", type=str, default=None, help="telegram bot token (defaults to config.yaml)")
    parser.add_argument("--config", type=str, default=DEFAULT_CONFIG, help="path to gateway config.yaml")
    args = parser.parse_args()

    token = resolve_bot_token(args.token, args.config)
    if not token or "YOUR_TELEGRAM" in token:
        print("missing valid bot_token (pass --token or set it in gateway/config.yaml)")
        return 1

    url = f"https://api.telegram.org/bot{token}/getUpdates"
    try:
        resp = requests.get(url, timeout=10)
        data = resp.json()
    except Exception as exc:
        print(f"cannot reach telegram api ({type(exc).__name__}: {exc})")
        return 1

    if resp.status_code != 200 or not data.get("ok"):
        desc = data.get("description", resp.text[:200])
        print(f"telegram api error (http {resp.status_code}): {desc}")
        return 1

    updates = data.get("result", [])
    chats = extract_chats(updates)

    if not chats:
        print("no chats found yet. send /start to @cold_chain_bb_bot (or /start@cold_chain_bb_bot in group) then run again.")
        return 0

    print("found chat ids:")
    for info in chats.values():
        print(f"  {info['id']:<16} [{info['type']}]  {info['label']}")

    print("\nconfig.yaml snippet:")
    print("chat_ids:")
    for info in chats.values():
        print(f'  - "{info["id"]}"  # {info["label"]}')
    return 0


if __name__ == "__main__":
    sys.exit(main())
