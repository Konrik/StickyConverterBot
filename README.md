# StickyConverterBot 2.0

[Open in Telegram](https://t.me/StickyConverterBot) · [Инструкция на русском](README.ru.md) · [Release notes](CHANGELOG.md)

Create a Telegram sticker pack from a 7TV emote, a photo, a GIF, a video or a public TikTok comment attachment. Start a private chat, choose a language and give your first pack a name.

## Try it

1. Send /start, then a link such as https://7tv.app/emotes/01FHPDFPMG000DWASEV07BSCYM 😂
2. Tap **Open** to install the pack. New emote links go to the selected pack.
3. For a photo or video, send the file and confirm the preview. Use **Clip** to choose a starting time. Attach transparent PNGs as files.
4. Send a Telegram sticker or a t.me/addstickers link to import a copy. For TikTok, share the comment itself. Private or unavailable comments cannot be imported.

Use /packs to select a pack and refresh changes made in Telegram. /new starts another pack, /language switches English and Russian, and /cancel stops an import after the current sticker. Each regular pack holds up to 120 stickers. Deletions are permanent.

## Self-hosting

Install Python 3.10 or later, FFmpeg with libvpx-vp9, FFprobe and curl. Make sure the executables are on PATH.

### Windows PowerShell

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\run.bat
```

The launcher asks for your BotFather token on first run. The local .env file stores the token. Never share it.

### Linux

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py --setup
```

For unattended use, set BOT_TOKEN in the environment or .env, then run main.py. Run one polling process per token. Keep data/bot.db across upgrades.

## Upgrading from 1.x

Stop the old bot. Install 2.0 in a clean directory and recreate your virtual environment. The previous TELEGRAM_BOT_TOKEN environment variable is supported. If your token was in config.py, move it to .env as BOT_TOKEN. ImageMagick is no longer required. The old users.db is not imported. Keep a backup. Version 2 creates packs directly instead of sending files for manual upload to @Stickers.

See [.env.example](.env.example) for settings. By default anyone can use the bot with separate packs. Set ALLOWED_USER_IDS to restrict access. Before enabling SHARED_PACK_MODE, configure the allowlist. The first participant becomes the owner.

Run tests with `python -m unittest discover -s tests -v` in the virtual environment. They use a temporary database and mock Telegram.

[MIT license](LICENSE)
