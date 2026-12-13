## StickyConverterBot 2.1.0

- Support single-media broadcasts with formatted captions, separate previews and post replacement.
- Default DeepSeek cost estimates and alerts to CNY. Switch to USD in the panel and keep separate thresholds for both currencies.
- Add opt-in DeepSeek Flash emoji suggestions and confirmed pack-wide replacement.
- Add a private `/admin` panel with usage estimates, activity reports, user controls, quotas, alerts, diagnostics and confirmed broadcasts.
- Back up `data/bot.db` before startup. New settings are optional and documented in `.env.example`.

## StickyConverterBot 2.0.0

Sticky now creates and manages Telegram sticker packs directly. Choose English or Russian with /start, name your pack and send a 7TV emote link. The bot sends the finished sticker back to your chat.

- Preview photos, GIFs, videos and attachments from public TikTok comments before adding them. Choose a clip or speed up long animations.
- Import Telegram packs, merge static and animated stickers, and skip duplicates. Full packs continue in a new part.
- Use /packs to sync Telegram edits, rename packs, change emoji, move stickers or remove them with confirmation.

**Upgrading from 1.x** — Stop the old process and install in a fresh directory with Python 3.10+, FFmpeg with VP9, FFprobe and curl. Set BOT_TOKEN in .env or run run.bat on Windows. The old TELEGRAM_BOT_TOKEN environment variable is also accepted. ImageMagick is no longer needed. Keep your old users.db as a backup. Version 2 uses data/bot.db and does not migrate the old user list. Existing packs created elsewhere can be copied by link.

## Что нового

Бот создаёт стикерпаки прямо в Telegram и присылает готовый стикер в чат. Добавлены предпросмотр фото, GIF и видео, импорт вложений из публичных комментариев TikTok, перенос наборов Telegram и синхронизация изменений через /packs. Язык можно поменять командой /language.

[Установка и обновление на русском](https://github.com/Konrik/StickyConverterBot/blob/v2.0.0/README.ru.md) · [English setup](https://github.com/Konrik/StickyConverterBot/blob/v2.0.0/README.md)
