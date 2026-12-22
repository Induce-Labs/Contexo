# Contexo — Chrome Web Store listing

**Name:** Contexo

**Category:** Productivity

**Language:** English

**Short description:** Save webpages, images and selected text to your Contexo workspace for easy organization and retrieval.

## Detailed description

Contexo helps you capture useful information from the web and organize it in one personal knowledge workspace.

- Save the current webpage with one click from the browser popup.
- Highlight useful text and save the selection alongside its source.
- Save online images and supported social content through the browser's context menu.
- Open your Contexo dashboard to see recent saves, organize your Collection and add items to Spaces.
- Connect your Contexo knowledge to compatible AI assistants, including ChatGPT and Claude, through the optional MCP connection in the dashboard.

Sign in to your Contexo account to save and access your items. Your browser extension and dashboard share your Contexo account, so you can organize your saves later.

## Listing fields

- Website and support URL — https://contexo-seven.vercel.app
- Support email — aiavatar086@gmail.com
- Privacy policy URL — https://contexo-seven.vercel.app/privacy (live and publicly accessible).
- Visibility for initial review — Unlisted.
- Version — 0.1.0.

## Privacy practices

**Single purpose:** Capture user-selected web content to the user's authenticated Contexo knowledge workspace and provide access to that workspace.

**Permission justifications**

| Manifest permission | Justification |
| --- | --- |
| activeTab | Access the active page when the user chooses to save the page or selected content. |
| contextMenus | Add context-menu actions for saving selected text, links, images and supported social content. |
| scripting | Inject or restore capture helpers when needed to read the selected content on the active webpage. |
| storage | Store the user's authenticated session, account details and short-lived authentication requests locally. |
| tabs | Identify the current tab, open the dashboard and authentication tabs, and support page- and context-sensitive capture actions. |
| HTTP and HTTPS host access / content scripts | Capture user-selected content across websites, detect supported page and media types and obtain page titles, URLs and relevant excerpts. Connect to the Contexo backend to save the requested item. |
| externally_connectable | Exchange authentication and sign-out messages with the Contexo production web origin. |

**Remote code:** No externally hosted executable JavaScript is required by the production package. Network requests exchange service data and authentication responses. Verify the answer against the final uploaded package.

**Data categories to disclose:** Personally identifiable information (account name and email); authentication information (session credentials); web history (page URLs selected for saving and associated source locations); website content (selected text, page excerpts, URLs, titles and media references). Review the dashboard's current category definitions and mark any additional category applicable to the actual collected data, including user-entered content and interactions if the applicable form definition covers capture actions.

**Limited use:** Confirm that personal data is used for the stated purpose and related user-facing functions, that transfers are limited to necessary service providers or user-authorized integrations, and that data is not sold or used for personalized advertising, subject to the publisher confirming actual practices.

## Review instructions

1. Install the extension and open its popup on a regular HTTPS webpage.
2. Sign into Contexo with a reviewer-accessible account. A new Google account can use the Google sign-in flow.
3. Use Save page and Save selection. Open the dashboard and check Recents or Collection for the saved items.
4. Test account selection and signing out from the dashboard or the popup.
5. If the review form requests credentials, provide a dedicated reviewer account securely in that form. Use a separate account and public demo content.

## Assets

- Upload `contexo-0.1.0-production.zip` as the extension package.
- Use `store-icon-128.png` for the listing icon.
- Upload the PNG files in `screenshots/` as screenshots. They show the actual bundled popup rendered with illustrative data, without real account information.

## References

- [Chrome Web Store privacy fields](https://developer.chrome.com/docs/webstore/cws-dashboard-privacy)
- [Publishing an extension](https://developer.chrome.com/docs/webstore/publish)
- [Screenshot and icon requirements](https://developer.chrome.com/docs/webstore/images)
