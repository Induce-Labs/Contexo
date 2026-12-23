# Telegram source

Users send texts and links to the Contexo bot. Each message is added to a Space only after the user
picks a Space and confirms for that message, using inline buttons in Telegram.

## How it works

1. **Connect:** Connections → Telegram → *Connect Telegram* (`POST /connections/telegram/link`) creates a
   single-use, 15-minute token (stored as a SHA-256 digest) and opens `t.me/<bot>?start=<token>`.
   `/start <token>` binds the sender's numeric Telegram ID to that Contexo user. One Telegram account per
   Contexo user, and one Contexo user per Telegram account.
2. **Receive:** a private message from a linked account is stored in `telegram_candidates`, AES-GCM
   encrypted, for up to 24 hours. Nothing else happens: no item is created, and there's no extraction,
   chunking, embedding or search indexing. The bot replies with one button per Space (the first 10)
   and *Dismiss*.
3. **Pick, then confirm:** picking a Space shows a consent message about AI processing with *Confirm*.
   Only *Confirm* calls `telegram.add_candidate_to_space`, which:
   - re-checks Space access on the server,
   - creates a normal saved item (text, or a link if the message is a single URL) with `metadata.provider = "telegram"`,
   - calls the shared `spaces.add_items` pipeline,
   - records consent (`confirmed_at`, `space_id`, `item_id`) and wipes the stored text,
   - all in one transaction. A failed add is shown as failed, with *Try again*.
4. **Dismiss / expiry / disconnect:** dismissing wipes the text. Unselected messages are purged after 24 hours.
   Disconnecting (on the web or with `/disconnect`) deletes pending messages and keeps items already added,
   like Drive and Notion.

Out of scope for now: groups and channels (the bot leaves them), forwarded messages (their author has not consented), photos, files, voice notes, and chat history.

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
