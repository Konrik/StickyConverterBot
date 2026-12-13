<p align="center">
  <a href="https://t.me/StickyConverterBot"><img src="assets/sticky.png" width="100%" alt="Sticky Converter Bot 2.1.0 — Telegram sticker packs"></a>
</p>

<p align="center">
  <strong>English</strong> · <a href="README.ru.md">Русский</a>
  &nbsp; / &nbsp; <a href="https://github.com/Konrik/StickyConverterBot/archive/refs/heads/main.zip">Download main (ZIP)</a>
  &nbsp; / &nbsp; <a href="#setup">Self-host</a>
  &nbsp; / &nbsp; <a href="LICENSE">MIT</a>
</p>

<h1 align="center">Make your own Telegram sticker pack</h1>

<p align="center">
  Send a 7TV emote, photo or clip. Sticky creates your pack and sends the sticker back to your chat.
</p>

<p align="center">
  <a href="https://t.me/StickyConverterBot"><img src="assets/telegram-en.png" width="224" alt="Open in Telegram"></a>
</p>

## Your first sticker

1. Open [@StickyConverterBot](https://t.me/StickyConverterBot), send `/start` and choose **English** or **Русский**.
2. Name your pack or tap the suggested name. Paste this example into the chat.

```text
https://7tv.app/emotes/01FHPDFPMG000DWASEV07BSCYM 😂
```

3. Tap **Open** to install the pack. Further links go to the selected pack. The emoji next to each link becomes that sticker’s shortcut.

## What can I send?

| Source | How it works |
| :--- | :--- |
| **7TV** | Send up to 10 emote links together. Send a set link separately to preview the count before importing. |
| **Photos & PNGs** | Preview the result, pick an emoji and confirm. Attach transparent PNGs as files to keep the background clear. |
| **GIFs & video** | Choose **Clip** and send a start time like `00:05`, or speed up the whole animation to fit three seconds. Audio is removed. |
| **TikTok** | Press and hold a public comment with a photo or sticker. Copy the **comment link** and send it to the bot. Each available attachment gets a preview. |
| **Telegram** | Send a sticker or a `t.me/addstickers/…` link. Copy a single sticker or merge whole packs into one. Originals stay intact. |

> [!TIP]
> Want to combine an old static pack and a video pack? Import the first into a new pack, then pick that same destination for the second. Sticky checks for duplicates and starts a new part when all 120 slots are filled.

## Manage your collection

Open **`/packs`** to sync Telegram changes, check free slots or switch the active pack. Send a sticker from a pack you manage to move it, change its emoji or remove it. **Hide** keeps the pack in Telegram. **Delete** is permanent.

<details>
<summary><b>All commands</b></summary>

| Command | Action |
| --- | --- |
| `/start` · `/help` | Get started or see examples |
| `/new Cats` · `/packs` | Name a new pack or manage existing ones |
| `/file` · `/tiktok` · `/import` | See upload and import instructions |
| `/emoji` · `/mode` | Choose automatic, fixed or manual emoji and adjust long animations |
| `/language` | Switch between English and Russian |
| `/cancel` | Cancel a draft or stop an import after the current sticker |

</details>

<a id="setup"></a>

## Emoji suggestions and admin tools

These features are available in [the main branch](https://github.com/Konrik/StickyConverterBot/archive/refs/heads/main.zip). Back up `data/bot.db` before updating. Set these optional values in your private `.env` and restart the bot.

| Setting | Purpose |
| --- | --- |
| `DEEPSEEK_API_KEY` | Enables DeepSeek Flash for users who opt in |
| `DEEPSEEK_DAILY_LIMIT=150` | Daily requests per user, reset at midnight UTC |
| `ADMIN_USER_ID` | One numeric Telegram user ID for the private `/admin` panel. Include it in `ALLOWED_USER_IDS` if configured |

**Emoji** · Use `/emoji` to opt in to Auto. Small sticker previews are sent to DeepSeek for 1–3 suggestions. API charges may apply. Explicit emoji take priority. Use `/emoji 😄` to return to a fixed emoji. Pack owners can choose **AI emoji for this pack** under `/packs` and confirm replacement. Stopping keeps completed edits.

**Administration** · Open `/admin` → **DeepSeek · Usage** for account balance and estimated bot costs. The panel includes activity charts, user search, per-user limits, VIP, blocking, service controls, diagnostics and alerts. VIP triples inherited limits. Individual overrides take priority. A sticker limit of zero means unlimited. An AI limit of zero prevents new requests.

**Balance alerts** · Go to `/admin` → **Alerts** or **DeepSeek · Usage** and choose CNY (default) or USD. Set a threshold in the selected currency, for example `2.50`. Each currency stores its own threshold, initially 5 CNY and 1 USD. Existing USD settings are preserved. Enable **Low balance** in Alerts for checks every 15 minutes. Missing balances are skipped. Cost estimates use the [CNY](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/) and [USD](https://api-docs.deepseek.com/quick_start/pricing/) Flash tariffs.

The database stores Telegram IDs, names, activity and up to 1,000 recent events. Alerts can include profile and pack links. Broadcasts support text or a single photo, video, GIF or file with an optional formatted caption. Review the preview and recipient count, then confirm or replace the post. Albums are unsupported. They exclude the administrator, blocked users and anyone outside the configured access list.

## Run your own bot

For an existing Ubuntu installation, see [automatic updates with systemd](deploy/README.md). GitHub Actions verifies every push to main. Only configured servers install changes.

[Download the source](https://github.com/Konrik/StickyConverterBot/archive/refs/heads/main.zip), extract it and open a terminal in the project directory. Install **Python 3.10+**, **FFmpeg** with VP9, **FFprobe** and **curl**. Create a bot with [@BotFather](https://t.me/BotFather) and keep its token private.

<details>
<summary><b>Windows · PowerShell</b></summary>

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\run.bat
```

Paste your token and press Enter. Input is hidden. For future starts, double-click `run.bat`.

</details>

<details>
<summary><b>Linux · Bash</b></summary>

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py --setup
```

For unattended startup, set `BOT_TOKEN` in the environment or in `.env`, then run `.venv/bin/python main.py`.

</details>

<details>
<summary><b>Access, upgrades and testing</b></summary>

- **Access** · By default, anyone can use the bot with separate packs. Set `ALLOWED_USER_IDS` before enabling `SHARED_PACK_MODE=true`. The first participant becomes the owner. See [.env.example](.env.example).
- **Storage** · Keep `.env` private and back up `data/bot.db`. Run one polling process per token.
- **From 1.x** · Stop the old process and install in a clean directory. Move the token from `config.py` to `BOT_TOKEN` in `.env`, or keep the `TELEGRAM_BOT_TOKEN` environment variable. Keep a backup of `users.db`. The old user list isn’t imported. ImageMagick is no longer required.
- **Tests** · In the virtual environment, run `python -m unittest discover -s tests -v`. The suite uses a temporary database and mocks Telegram.

</details>
