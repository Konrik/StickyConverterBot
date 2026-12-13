"""Messages for the current Telegram update. English is the default."""
from contextlib import contextmanager
from contextvars import ContextVar

_language = ContextVar("language", default="en")


@contextmanager
def use_language(language: str | None):
    token = _language.set(language or "en")
    try:
        yield
    finally:
        _language.reset(token)


def local(english, russian):
    return russian if _language.get() == "ru" else english


def tr(key: str, *args) -> str:
    english, russian = MESSAGES[key]
    return (russian if _language.get() == "ru" else english).format(*args)


MESSAGES = {
    "admin": ("Admin panel", "Панель администратора"),
    "maintenance": ("Maintenance in progress. Try again later.", "Идут технические работы. Попробуй позже."),
    "source_off": ("This source is temporarily disabled.", "Этот источник временно отключён."),
    "sticker_limit": ("Daily sticker limit reached until 00:00 UTC.", "Лимит стикеров исчерпан до 00:00 UTC."),
    "ai_disabled": ("AI temporarily disabled.", "ИИ временно отключён."),
    "usage": ("API usage and notifications", "Расход API и уведомления"),
    "usage_title": ("📊 DeepSeek Flash · Bot usage (UTC)", "📊 DeepSeek Flash · Статистика бота (UTC)"),
    "balance": ("Account balance · {}", "Баланс аккаунта · {}"),
    "balance_unknown": ("Unavailable", "Недоступен"),
    "today": ("Today", "Сегодня"),
    "yesterday": ("Yesterday", "Вчера"),
    "week": ("Last 7 days", "За 7 дней"),
    "month": ("Last 30 days", "За 30 дней"),
    "usage_row": (
        "{}\nRequests {} · Tokens {}\nErrors {} · Cache hits {} · API users {}",
        "{}\nЗапросов {} · Токенов {}\nОшибок {} · Из кеша {} · Пользователей API {}",
    ),
    "usage_note": (
        "Daily requests per user · {}. Failed attempts count toward the limit. History starts when tracking was enabled.\n\nTap to toggle private notifications.",
        "Запросов в сутки на человека · {}. Неудачные попытки входят в лимит. История доступна с начала учёта.\n\nНажми на кнопку, чтобы переключить личные уведомления.",
    ),
    "log_starts": ("Bot starts", "Запуски бота"),
    "log_stickers": ("Packs and stickers", "Наборы и стикеры"),
    "on": ("On", "Вкл"),
    "off": ("Off", "Выкл"),
    "user_started": ("👋 Bot started · /start", "👋 Запуск бота · /start"),
    "user_added": ("🖼 Stickers added · {}", "🖼 Добавлено стикеров · {}"),
    "new_log_pack": ("🆕 New pack", "🆕 Новый набор"),
    "em_auto": ("✨ Auto · DeepSeek Flash", "✨ Авто · DeepSeek Flash"),
    "em_fixed": ("Fixed emoji", "Один эмодзи для всех"),
    "em_manual": ("Ask me each time", "Спрашивать каждый раз"),
    "mode_saved": ("New stickers · {}", "Новые стикеры · {}"),
    "emoji_settings": (
        "New stickers · {}\nDefault {} · Change with /emoji 😎\n\nAuto sends small previews to DeepSeek Flash for 1–3 emoji. API charges may apply. Requests left today (UTC) · {}.\nYour own emoji takes priority. Telegram imports keep their emoji.",
        "Новые стикеры · {}\nПо умолчанию {} · Изменить командой /emoji 😎\n\nВ режиме «Авто» бот отправляет миниатюры в DeepSeek Flash для подбора 1–3 эмодзи. Запросы к API платные. До конца суток по UTC осталось запросов · {}.\nТвой эмодзи важнее. При импорте из Telegram сохраняется исходный эмодзи.",
    ),
    "manual_prompt": ("Send one emoji for links without an emoji.", "Пришли один эмодзи для ссылок без эмодзи."),
    "ai_pack": ("✨ AI emoji for this pack", "✨ ИИ-эмодзи для всего набора"),
    "ai_confirm": ("Replace emoji", "Заменить эмодзи"),
    "ai_warn": (
        "Replace all emoji in «{}»?\nStickers · {}\n\nDeepSeek Flash will receive small previews and choose 1–3 emoji per sticker. Up to one paid request per sticker. Requests left today (UTC) · {}.\n\nSkipped stickers keep their emoji. Changes cannot be undone automatically.",
        "Заменить все эмодзи в наборе «{}»?\nСтикеров · {}\n\nDeepSeek Flash получит миниатюры и подберёт по 1–3 эмодзи. До одного платного запроса на стикер. До конца суток по UTC осталось запросов · {}.\n\nПропущенные стикеры сохранят свои эмодзи. Автоматического отката нет.",
    ),
    "ai_progress": ("Checked {}/{} · Updated {}", "Проверено {}/{} · Обновлено {}"),
    "ai_summary": ("«{}»\nUpdated {} · Skipped {}", "«{}»\nОбновлено {} · Пропущено {}"),
    "ai_stopped": ("Stopped. Completed edits stay in place.", "Остановлено. Сделанные изменения сохранены."),
    "ai_off": ("DeepSeek is not configured.", "У бота не настроен ключ DeepSeek."),
    "ai_fallback": ("Used {} where AI failed.", "Где ИИ не справился, использован {}."),
    "ai_auth": ("Check the DeepSeek API key and balance.", "Проверь ключ и баланс DeepSeek."),
    "ai_invalid": ("Could not read the preview or emoji.", "Не удалось распознать миниатюру или эмодзи."),
    "ai_no_frame": ("No Telegram preview available.", "У стикера нет миниатюры Telegram."),
    "ai_network": ("DeepSeek is unavailable. Try later.", "DeepSeek недоступен. Попробуй позже."),
    "ai_telegram": ("Telegram could not process a sticker. Try later.", "Telegram не смог обработать стикер. Попробуй позже."),
    "ai_limit": ("Daily AI limit reached. Resets at 00:00 UTC.", "Лимит ИИ исчерпан до 00:00 UTC."),
    "tiktok": ("Import a TikTok comment", "Вложение из комментария TikTok"),
    "tt_prompt": (
        "In TikTok, press and hold a public comment with a sticker or photo, copy its link and send it here. You can add an emoji after the link.",
        "В TikTok зажмите публичный комментарий со стикером или фото, скопируйте ссылку на комментарий и отправьте сюда. Рядом можно поставить эмодзи.",
    ),
    "tt_link": ("Copy the link to the comment itself, not just the video.", "Нужна ссылка на сам комментарий. Скопируйте её через меню комментария в TikTok."),
    "tt_empty": ("No public attachment found in the comments I could check.", "В доступных комментариях не нашёл вложение. Проверьте ссылку и доступность комментария."),
    "tt_network": ("TikTok didn’t return the comment. Try again later.", "TikTok не отдал комментарий. Попробуйте позже."),
    "tt_curl": ("The bot needs curl to open TikTok links.", "Для ссылок TikTok на компьютере бота нужен curl."),
    "tt_media": ("Couldn’t load the attachment. Try a fresh link.", "Не удалось загрузить вложение. Попробуйте свежую ссылку."),
    "tt_loading": ("Looking for the TikTok comment…", "Ищу комментарий в TikTok…"),
    "tt_partial": ("Attachments skipped — {}.", "Не удалось обработать вложений — {}."),
    "tt_ready": ("TikTok previews ready — {}.", "Готово предпросмотров из TikTok — {}."),
    "tt_one": ("Send one TikTok link at a time.", "Пришлите одну ссылку TikTok за раз."),
    "checking": ("Checking {} stickers for duplicates…", "Проверяю стикеры на повторы. Всего — {}…"),
    "saved_media": ("\nI’ll keep the preview while you choose a name.", "\nСохраню предпросмотр, пока вы выбираете название."),
    "file": (
        "Add a file",
        "📎 Добавить из файла",
    ),
    "import": (
        "Import from Telegram",
        "Импорт из Telegram",
    ),
    "media_hint": (
        "\n\nYou can also send a photo, GIF, video, sticker, Telegram pack link or a link to a TikTok comment with an attachment.",
        "\n\nМожно прислать фото, GIF, видео, стикер, ссылку на набор Telegram или на комментарий TikTok с вложением.",
    ),
    "file_prompt": (
        "Send a photo, PNG, GIF or video up to 20 MB. For transparency, attach the PNG as a file. You can add an emoji in the caption. I’ll show a preview before adding it.",
        "Пришлите фото, PNG, GIF или видео до 20 МБ. Для прозрачности отправьте PNG как файл. Можно указать эмодзи в подписи. Сначала покажу результат.",
    ),
    "import_prompt": (
        "Send a sticker or a t.me/addstickers/… link. I’ll copy stickers into a pack you choose. The original stays unchanged.",
        "Пришлите стикер или ссылку t.me/addstickers/… Скопирую стикеры в выбранный набор. Оригинал останется без изменений.",
    ),
    "large_upload": (
        "This file exceeds 20 MB. Send a shorter clip or a smaller file.",
        "Файл больше 20 МБ. Пришлите короткий фрагмент или уменьшенную копию.",
    ),
    "bad_upload": (
        "I can’t read this file. Send a JPEG, PNG, WebP, GIF or MP4.",
        "Не удалось прочитать файл. Пришлите JPEG, PNG, WebP, GIF или MP4.",
    ),
    "bad_time": (
        "Enter a start time within the clip, e.g. 00:02 or 1.5.",
        "Укажите время внутри ролика, например 00:02 или 1,5.",
    ),
    "webp_trim": (
        "To choose a start time, send this animation as GIF or MP4.",
        "Для выбора начала пришлите эту анимацию в GIF или MP4.",
    ),
    "breakdown": (
        "Static {} · Animated {} · Video {}",
        "Статичные {} · Анимации {} · Видео {}",
    ),
    "regular_only": (
        "Only regular sticker packs are supported. Masks and custom emoji need separate sets.",
        "Поддерживаются обычные наборы стикеров. Для масок и кастомных эмодзи нужны отдельные наборы.",
    ),
    "add_one": (
        "Copy this sticker",
        "Скопировать стикер",
    ),
    "whole": (
        "Import entire pack",
        "Импортировать весь набор",
    ),
    "sticker_choice": (
        "What would you like to copy?",
        "Что скопировать?",
    ),
    "bad_set": (
        "I can’t open this sticker pack. Check the link.",
        "Не удалось открыть стикерпак. Проверьте ссылку.",
    ),
    "destination": (
        "Choose a destination or create a new pack.",
        "Выберите, куда добавить стикеры, или создайте новый набор.",
    ),
    "ask_emoji": (
        "Send one emoji, e.g. 😂",
        "Пришлите один эмодзи, например 😂",
    ),
    "confirm_add": (
        "Add to “{}”? {} of 120 slots used.",
        "Добавить в «{}»? Занято {} из 120 мест.",
    ),
    "muted": (
        "No sound",
        "Без звука",
    ),
    "fast": (
        "Full clip ({:.1f} s) sped up to 3 s",
        "Весь ролик ({:.1f} с) ускорен до 3 с",
    ),
    "interval": (
        "From {:g} to {:g} s · Original {:.1f} s",
        "От {:g} до {:g} с · Оригинал {:.1f} с",
    ),
    "import_stats": (
        "To add {} · Skipping {} duplicates · Free in existing parts {}",
        "К добавлению {} · Повторов {} · Свободно в существующих частях {}",
    ),
    "move_note": (
        "After checking the copy, I’ll remove this sticker from the source pack.",
        "После проверки копии удалю стикер из исходного набора.",
    ),
    "distribution": (
        "After adding, by part — {}. Earlier gaps are filled before creating another part.",
        "После добавления по частям — {}. Перед созданием следующей части заполню свободные места.",
    ),
    "move": (
        "Move",
        "Переместить",
    ),
    "add_confirm": (
        "✅ Add",
        "✅ Добавить",
    ),
    "other_pack": (
        "Other pack",
        "Другой набор",
    ),
    "edit_emoji": (
        "Change emoji",
        "Изменить эмодзи",
    ),
    "clip": (
        "✂️ Clip",
        "✂️ Фрагмент",
    ),
    "ask_clip": (
        "Send the start time, e.g. 00:05. I’ll take up to 3 seconds. Or choose to speed up the whole video.",
        "Пришлите начало, например 00:05. Возьму до 3 секунд с этой отметки. Или ускорьте весь ролик.",
    ),
    "unavailable_pack": (
        "Unavailable · Hide {}",
        "Недоступен · Скрыть {}",
    ),
    "hidden": (
        "Hidden packs",
        "Скрытые наборы",
    ),
    "restore_prompt": (
        "Select a pack to show it again.",
        "Нажмите на набор, чтобы вернуть его в список.",
    ),
    "share": (
        "Share link",
        "Поделиться",
    ),
    "refresh": (
        "Refresh",
        "Обновить",
    ),
    "rename": (
        "Rename",
        "Переименовать",
    ),
    "clean": (
        "Clean up",
        "Очистка",
    ),
    "hide": (
        "Hide from list",
        "Скрыть из списка",
    ),
    "delete_pack": (
        "Delete pack",
        "Удалить набор",
    ),
    "free": (
        "{} free",
        "Свободно {}",
    ),
    "hidden_ok": (
        "Hidden from the list. The pack still exists in Telegram. Find it in /packs → Hidden packs.",
        "Набор скрыт из списка и остаётся в Telegram. Вернуть его можно в /packs → Скрытые наборы.",
    ),
    "remove_one": (
        "Remove sticker",
        "Удалить стикер",
    ),
    "belongs": (
        "This sticker belongs to “{}”.",
        "Стикер из набора «{}».",
    ),
    "emoji_changed": (
        "New emoji — {}",
        "Новый эмодзи — {}",
    ),
    "kept": (
        "Copy added. Please check the source pack before removing the original.",
        "Копия добавлена. Проверьте исходный набор перед удалением оригинала.",
    ),
    "moved": (
        "The original has been removed.",
        "Оригинал удалён из прежнего набора.",
    ),
    "wrong_pack": (
        "Send stickers from “{}” only.",
        "Пришлите стикеры из «{}».",
    ),
    "uncheck": (
        "Deselect #{} {}",
        "Снять выбор №{} {}",
    ),
    "review": (
        "Review selection ({})",
        "Проверить выбор ({})",
    ),
    "collect": (
        "“{}” · Selected {}\nSend stickers to select them. Send one again to deselect it.",
        "«{}» · Выбрано {}\nПрисылайте стикеры для выбора. Отправьте ещё раз, чтобы снять выбор.",
    ),
    "no_dupes": (
        "No exact duplicates found.",
        "Точных дубликатов нет.",
    ),
    "dupes_found": (
        "Found {} exact copies in “{}”. Nothing has been removed.",
        "Точных копий — {} в «{}». Пока ничего не удалено.",
    ),
    "ask_rename": (
        "Send a new title (up to 50 characters). The link stays the same.",
        "Пришлите новое название до 50 символов. Ссылка не изменится.",
    ),
    "last_sticker": (
        "This would leave an empty pack. Keep at least one sticker or delete the entire pack separately.",
        "Набор станет пустым. Оставьте хотя бы один стикер или удалите весь набор отдельной командой.",
    ),
    "clean_hint": (
        "“{}” · Choose stickers manually or look for exact copies in your other packs. I’ll ask before deleting anything.",
        "«{}» · Выберите стикеры вручную или найдите точные копии из других ваших наборов. Перед удалением попрошу подтверждение.",
    ),
    "bulk": (
        "Select stickers",
        "Выбрать стикеры",
    ),
    "dupes": (
        "Find duplicates",
        "Найти дубликаты",
    ),
    "changed": (
        "The pack changed. Open /packs and check the selection again.",
        "Набор изменился. Откройте /packs и проверьте выбор заново.",
    ),
    "warning": (
        "Delete “{}” from Telegram? All {} stickers and the link t.me/addstickers/{} will be lost.",
        "Удалить «{}» из Telegram? Будут потеряны все стикеры ({}) и ссылка t.me/addstickers/{}.",
    ),
    "last_warning": (
        "Final confirmation. Delete “{}” permanently? {} stickers. No undo.\nt.me/addstickers/{}",
        "Последнее подтверждение. Удалить «{}» навсегда? Стикеров {}. Отменить удаление нельзя.\nt.me/addstickers/{}",
    ),
    "delete_forever": (
        "Delete permanently",
        "Удалить навсегда",
    ),
    "continue": (
        "Continue",
        "Продолжить",
    ),
    "remove_check": (
        "“{}” · Remove {} stickers permanently? {} will remain.",
        "«{}» · Удалить безвозвратно {} стикеров? Останется {}.",
    ),
    "remove": (
        "Delete",
        "Удалить",
    ),
    "erased": (
        "Deleted “{}” from Telegram.",
        "Набор «{}» удалён из Telegram.",
    ),
    "removed": (
        "Removed {} of {} stickers.",
        "Удалено {} из {} стикеров.",
    ),
    "start": ("Get started", "Начать работу"),
    "packs": ("Open or select a pack", "Открыть или выбрать набор"),
    "new": ("Create a sticker pack", "Начать новый набор"),
    "emoji": ("Emoji settings and AI", "Настройки эмодзи и ИИ"),
    "mode": ("Adjust long animations", "Настроить длинные анимации"),
    "cancel": ("Cancel the current action", "Отменить действие"),
    "help": ("Examples and commands", "Примеры и команды"),
    "guide": (
        "Send a 7TV emote link to create a sticker pack. Each new link adds a sticker to the selected pack.\n\nTry sending this link\nhttps://7tv.app/emotes/01FHPDFPMG000DWASEV07BSCYM 😂\n\nSend up to 10 links at once. To import a whole 7TV set, send its link separately. I’ll show you how many emotes it contains before importing.",
        "Для первого набора выберите название в /start и пришлите ссылку на смайл с 7TV. По первой ссылке я создам стикерпак, а следующие смайлы добавлю в него.\n\nНапример, отправьте\nhttps://7tv.app/emotes/01FHPDFPMG000DWASEV07BSCYM 😂\n\nМожно отправить до 10 ссылок за раз. Чтобы перенести целый набор 7TV, пришлите ссылку на него отдельно. Сначала покажу количество смайлов.",
    ),
    "open_pack": ("Open “{}”", "Открыть «{}»"),
    "my_packs": ("My packs", "Мои наборы"),
    "new_pack": ("New pack", "Новый набор"),
    "cancel_button": ("Cancel", "Отмена"),
    "retry": (
        "Telegram asks you to wait {} seconds. Then send the link again.",
        "Telegram просит подождать {} сек. Затем повторите ссылку.",
    ),
    "emoji_rejected": (
        "Telegram didn’t accept that emoji. Try sending the link with ⭐.",
        "Telegram не принял эмодзи. Попробуйте отправить ссылку с ⭐.",
    ),
    "missing_pack": (
        "This pack is unavailable. Use /new to create one or /packs to select another.",
        "Набор недоступен. Создайте новый через /new или выберите другой в /packs.",
    ),
    "rejected": (
        "Telegram didn’t accept this sticker. Try another emote.",
        "Telegram отклонил стикер. Попробуйте другой смайл.",
    ),
    "offline": (
        "I can’t reach Telegram. Send the link again later.",
        "Нет связи с Telegram. Повторите ссылку позже.",
    ),
    "failed": (
        "I couldn’t process this emote. Try a different link.",
        "Не удалось обработать смайл. Попробуйте другую ссылку.",
    ),
    "active": ("✓ Selected", "✓ Выбран"),
    "select": ("Select", "Выбрать"),
    "back": ("← Back", "← Назад"),
    "next": ("Next →", "Далее →"),
    "choose_pack": (
        "Tap a pack to manage it, or select where to add new stickers.",
        "Нажмите на название для управления или выберите, куда добавлять стикеры.",
    ),
    "draft": ("Send a file or a 7TV link for “{}”.", "Для «{}» пришлите файл или ссылку на смайл с 7TV."),
    "first_name": (
        "What would you like to call your first sticker pack?",
        "Как назовём ваш первый стикерпак?",
    ),
    "new_name": ("What would you like to call your new sticker pack?", "Как назовём новый стикерпак?"),
    "invalid_name": (
        "Please use a name between 1 and 50 characters long.",
        "Название должно содержать от 1 до 50 символов.",
    ),
    "saved_link": (
        "\nI saved your link. No need to send it again.",
        "\nСсылку сохранил, повторять её не нужно.",
    ),
    "name_hint": (
        "\n\nType a name or tap the suggestion below.",
        "\n\nНапишите своё название или выберите готовое кнопкой ниже.",
    ),
    "named": (
        "Your pack will be called “{}”.\n\nSend a 7TV link, photo, GIF, video or Telegram sticker. You can include an emoji in the caption.",
        "«{}» — так будет называться ваш набор.\n\nПришлите ссылку на 7TV, фото, GIF, видео или стикер Telegram. В подписи можно поставить эмодзи.",
    ),
    "preparing_many": ("Preparing stickers…", "Готовлю стикеры…"),
    "preparing": ("Preparing your sticker…", "Готовлю стикер…"),
    "stopping": (
        "Stopping. Completed changes will stay in place.",
        "Останавливаю. Сделанные изменения сохранятся.",
    ),
    "cancelled": ("Cancelled. You can send another link.", "Отменено. Можно прислать другую ссылку."),
    "denied": ("Access denied", "Нет доступа"),
    "wait": ("Please wait for the upload to finish.", "Дождитесь окончания загрузки."),
    "expired": (
        "That choice has expired. Use /start to begin again.",
        "Этот выбор уже закрыт. Чтобы начать заново, нажмите /start.",
    ),
    "selected": ("I’ll add new stickers to “{}”.", "Следующие смайлы добавлю в «{}»."),
    "will_speed": ("I’ll speed up long animations.", "Буду ускорять длинные анимации."),
    "will_trim": ("I’ll trim long animations.", "Буду обрезать длинные анимации."),
    "restricted": (
        "Access is restricted. Your Telegram ID is {}.",
        "Доступ ограничен. Ваш Telegram ID — {}.",
    ),
    "current": ("\n\nSelected pack — “{}”.", "\n\nВыбран набор «{}»."),
    "shared": ("\nEveryone shares the same sticker pack.", "\nВключён общий набор для всех участников."),
    "commands": (
        "\n\n/new Name — create a pack\n/packs — switch packs\n/emoji — emoji settings and AI\n/mode — adjust animations\n/language — change language\n/cancel — cancel",
        "\n\n/new Название — новый набор\n/packs — сменить набор\n/emoji — настройки эмодзи и ИИ\n/mode — анимации\n/language — сменить язык\n/cancel — отмена",
    ),
    "busy": (
        "I’m processing the previous link. Wait for it to finish before sending another one.",
        "Ещё обрабатываю предыдущую ссылку. Отправьте новую после завершения.",
    ),
    "owner_only": (
        "Only the pack owner can change shared settings.",
        "Общие настройки может менять только владелец набора.",
    ),
    "speed_mode": ("speed up", "ускорение"),
    "trim_mode": ("trim", "обрезка"),
    "mode_prompt": (
        "How should I handle animations longer than 3 seconds? Current setting — {}.",
        "Что делать с анимациями длиннее 3 секунд? Сейчас выбрано {}.",
    ),
    "speed_button": ("Speed up", "Ускорять"),
    "trim_button": ("Trim", "Обрезать"),
    "emoji_prompt": (
        "The current emoji is {}. To change it, send /emoji 😄",
        "Сейчас использую {}. Для смены отправьте /emoji 😄",
    ),
    "emoji_set": (
        "I’ll use {} if you send a link without an emoji.",
        "Без подсказки рядом со ссылкой буду использовать {}.",
    ),
    "one_set": (
        "Send a single 7TV set link in a separate message.",
        "Пришлите ссылку на один набор отдельным сообщением.",
    ),
    "limit": (
        "Send up to 10 emote links or one 7TV set link at a time.",
        "Отправьте до 10 ссылок за раз или одну ссылку на набор 7TV.",
    ),
    "example": (
        "Send an emote or set link from 7tv.app. See /help for an example.",
        "Пришлите ссылку на смайл или набор с 7tv.app. Пример есть в /help.",
    ),
    "loading": ("Loading the set from 7TV…", "Загружаю набор с 7TV…"),
    "preview": (
        "“{}” · {} emotes on 7TV\nI’ll import them into a separate pack. If you import again, I’ll skip emotes already in the pack.",
        "«{}» · смайлов на 7TV — {}.\nПеренесу в отдельный стикерпак. При повторном импорте пропущу уже добавленные смайлы.",
    ),
    "import_button": ("Import", "Импортировать"),
    "progress": ("“{}” · Processed {} of {}\nAdded {}", "«{}» · обработано {} из {}\nДобавлено {}"),
    "stop": ("Stop", "Остановить"),
    "link": ("Link {}", "Ссылка {}"),
    "created": (
        "I created “{}” with your first sticker. Tap Open to install the pack.",
        "Создал «{}» с первым стикером. Нажмите «Открыть», чтобы установить набор.",
    ),
    "duplicate": ("This emote is already in “{}”.", "Этот смайл уже есть в «{}»."),
    "added": ("Sticker added to “{}”.", "Стикер добавлен в «{}»."),
    "upload_cancelled": ("Upload cancelled.", "Загрузка отменена."),
    "done": ("Done", "Готово"),
    "stopped": ("Stopped at {} of {}", "Остановлено на {} из {}"),
    "summary": (
        "{} · “{}”\nAdded {} · Already in pack {} · Errors {}",
        "{} · «{}»\nДобавлено {} · уже было {} · ошибок {}",
    ),
    "resend": ("\nYou can send the link again.", "\nМожно отправить ссылку повторно."),
    "more": ("\nFind the other parts in /packs.", "\nОстальные части доступны через /packs."),
    "image_large": ("This image is too large.", "Слишком большое изображение."),
    "image_invalid": ("I couldn’t open this image.", "Не удалось открыть изображение."),
    "image_size": (
        "I couldn’t compress this sticker to 512 KB.",
        "Не удалось сжать статичный стикер до лимита 512 КБ.",
    ),
    "video_invalid": ("I couldn’t read this animation.", "Не удалось декодировать анимацию."),
    "video_large": ("This animation is too large to process.", "Анимация слишком большая для обработки."),
    "ffmpeg": (
        "FFmpeg couldn’t run. Ask the bot owner to check FFMPEG_PATH.",
        "Не удалось запустить или завершить FFmpeg. Проверьте FFMPEG_PATH.",
    ),
    "vp9": ("FFmpeg couldn’t encode this video as VP9.", "FFmpeg не смог закодировать видео в VP9."),
    "no_frames": ("This animation contains no frames.", "В файле анимации нет кадров."),
    "video_size": (
        "I couldn’t compress this video sticker to 256 KB. The smallest version was {:.0f} KB.",
        "Не удалось ужать видеостикер до 256 КБ (минимум получилось {:.0f} КБ).",
    ),
    "invalid_id": ("7TV returned an invalid emote ID.", "7TV вернул неверный идентификатор смайла."),
    "timeout": ("7TV isn’t responding. Try again later.", "7TV не отвечает. Попробуйте позже."),
    "not_found": ("Nothing found on 7TV. Check the link.", "Ничего не найдено на 7TV. Проверьте ссылку."),
    "http": ("7TV returned HTTP error {}.", "7TV вернул ошибку HTTP {}."),
    "unavailable": ("7TV is temporarily unavailable.", "7TV временно недоступен."),
    "invalid_response": ("7TV returned an invalid response.", "Некорректный ответ от 7TV API."),
    "empty_set": ("This set has no available emotes.", "В наборе нет доступных смайлов."),
    "file_large": ("This emote exceeds 16 MB.", "Файл смайла больше 16 МБ."),
    "download": (
        "I couldn’t download this emote from 7TV. Try again later.",
        "Не удалось скачать смайл с 7TV. Повторите позже.",
    ),
    "search": ("I couldn’t search 7TV. Try again later.", "Ошибка поиска на 7TV."),
    "sped_up": ("\nI sped up the animation to fit 3 seconds.", "\nАнимацию ускорил до 3 секунд."),
    "trimmed": ("\nI trimmed the animation to 3 seconds.", "\nАнимацию обрезал до 3 секунд."),
    "language": ("Change language", "Сменить язык"),
    "language_set": ("Language set to English.", "Выбран русский язык."),
}
