# Telegram source

Users send texts, links, photos and files to the Contexo bot. Each message is saved only after the user
taps a button for that message in Telegram: *Just save it* (Recents and Collection, no AI processing) or
a Space followed by *Confirm* (AI processing in that Space).

## How it works

1. **Connect:** Connections → Telegram → *Connect Telegram* (`POST /connections/telegram/link`) creates a
   single-use, 15-minute token (stored as a SHA-256 digest) and shows the message `/start <token>` for the user to copy and send to the bot in the Telegram app. Nothing is opened in the browser.
   `/start <token>` binds the sender's numeric Telegram ID to that Contexo user. One Telegram account per
   Contexo user, and one Contexo user per Telegram account.
2. **Receive:** a private message from a linked account is stored in `telegram_candidates`, AES-GCM
   encrypted, for up to 1 hour. For photos and files only Telegram's `file_id` and the file name are
   stored; the bytes are not downloaded yet. Nothing else happens: no item is created, and there's no
   extraction, chunking, embedding or search indexing. The bot replies with *Just save it*, *Add to a Space*
   and *Dismiss*; *Add to a Space* then lists the Spaces, 8 per page with *More* / *Previous*, and *Back*.
   An album (several photos or files sent together) gets one prompt for all of it, up to 5 items; larger albums
   are refused. The album id is kept inside each item's encrypted payload, so no extra column is needed. Files must be an upload format Contexo supports and at most 20 MB
   (the Bot API download limit).
3. **Save** (*Just save it*), or **pick, then confirm** (picking a Space shows a consent message about AI
   processing with *Confirm*). Only these call `telegram.add_candidate_to_space`, which:
   - re-checks Space access on the server (when a Space was chosen),
   - creates a normal saved item: text, or a link if the message is a single URL (`metadata.provider = "telegram"`);
     photos and files are downloaded then and stored through the shared upload path `store_file`
     (`metadata.source_provider = "telegram"`), exactly like a web upload or a Drive import,
   - calls the shared `spaces.add_items` pipeline only when a Space was chosen; without one the item is in
     Recents and Collection and no AI runs,
   - records consent (`confirmed_at`, `space_id` or NULL, `item_id`) and wipes the stored payload.
   A failed save is shown as failed, with *Try again*. A file whose contents don't match its type is refused.
   Known limit: `store_file` commits on its own connection, so a file saved before a failed Space add stays in
   Collection, and *Try again* saves a second copy.
4. **Add something already saved (`/addtospace`):** lists only items saved through Telegram (from the bot's
   own `telegram_candidates` records, newest first, 8 per page, with an icon and "how long ago"); other Contexo
   items are never listed or accepted. Picking one replies to the original Telegram message, so the user sees the
   photo or file itself, then shows the Spaces and a one-line AI-processing confirmation. In the Space list,
   Spaces that already hold the item are ticked and tapping one only says it's already
   there. *Cancel* closes the picker. *Confirm* calls the
   shared `spaces.add_items`. Nothing is re-sent or re-uploaded. New photos are named by their caption's first
   line, else "Telegram photo, <date>".
5. **Dismiss / expiry / disconnect:** dismissing wipes the payload. Unsaved messages expire after 1 hour (and are purged); `/addtospace` menus also stop working after 1 hour.
   Disconnecting (on the web or with `/disconnect`) deletes pending messages and keeps items already saved,
   like Drive and Notion.

Out of scope for now: groups and channels (the bot leaves them), forwarded messages (their author has not consented), voice notes, videos, photo captions, and chat history.

## Setup

1. Create the bot with [@BotFather](https://t.me/BotFather) and keep group privacy **on**.
2. Set these in `apps/api/.env`. Never commit them.
   ```
   TELEGRAM_BOT_TOKEN=<from BotFather>
   TELEGRAM_WEBHOOK_SECRET=<random, e.g. python -c "import secrets;print(secrets.token_urlsafe(32))">
   TELEGRAM_BOT_USERNAME=<bot username without @>
   ```
   `PROVIDER_TOKEN_ENCRYPTION_KEY` must also be set, because it encrypts the pending messages.
3. Apply `db/migrations/073_telegram.sql`.

### Local development (long polling)

```
cd apps/api
.venv/Scripts/python -m app.services.telegram poll
```
This removes any webhook first. Don't poll while a deployed environment uses the same bot's webhook.
Use a separate dev bot.

### Production (webhook)

```
python -m app.services.telegram set-webhook https://<api-host>/api/v1/webhooks/telegram
python -m app.services.telegram webhook-info
```
This registers the secret token, limits `allowed_updates` to `message` and `callback_query`, and sets the
bot's command menu. Requests without the matching `X-Telegram-Bot-Api-Secret-Token` get a 401 response.

## Security notes

- The bot token only exists in server config. Bot API errors are re-raised without the request URL, and httpx
  logging stays at WARNING because its request log would include the token.
- Message text is never logged.
- The webhook has no user JWT. After verifying the secret, it resolves the linked user with `SECURITY DEFINER`
  functions, then works through that user's row-level-security connection, like MCP tokens.
