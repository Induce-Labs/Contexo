/**
 * Inject Contexo actions into X (Twitter) native more/share menus.
 * Uses documented data-testid hooks; skips injection if markup is missing.
 */

function isXHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  return (
    host === "x.com" ||
    host === "twitter.com" ||
    host === "mobile.twitter.com" ||
    host.endsWith(".x.com") ||
    host.endsWith(".twitter.com")
  );
}

function isHttpUrl(value: string): boolean {
  return value.startsWith("http://") || value.startsWith("https://");
}

const SKIP_HANDLES = new Set([
  "home",
  "explore",
  "search",
  "i",
  "settings",
  "messages",
  "notifications",
  "compose",
  "login",
  "signup",
  "tos",
  "privacy",
]);

type MenuKind = "more" | "share" | "photo" | "profile";

let pendingMenuKind: MenuKind | null = null;
let activeTweet: Element | null = null;
let lastClickElement: Element | null = null;
let observer: MutationObserver | null = null;

function profileUrlFromTweet(tweet: Element): string | null {
  const links = tweet.querySelectorAll("a[href]");
  for (const anchor of links) {
    const href = anchor.getAttribute("href") || "";
    const match = href.match(/^\/([A-Za-z0-9_]+)\/?$/);
    if (!match) continue;
    const handle = match[1];
    if (SKIP_HANDLES.has(handle.toLowerCase())) continue;
    return `https://x.com/${handle}`;
  }
  return null;
}

function statusUrlFromTweet(tweet: Element): string | null {
  const links = tweet.querySelectorAll('a[href*="/status/"]');
  for (const anchor of links) {
    const href = anchor.getAttribute("href") || "";
    const match = href.match(/\/([A-Za-z0-9_]+)\/status\/(\d+)/);
    if (!match) continue;
    return `https://x.com/${match[1]}/status/${match[2]}`;
  }
  return null;
}

function showSaveNotice(text: string, ok: boolean): void {
  const id = "contexo-save-notice";
  document.getElementById(id)?.remove();
  const el = document.createElement("div");
  el.id = id;
  el.setAttribute("role", "status");
  el.textContent = text;
  el.style.cssText = [
    "position:fixed",
    "z-index:2147483647",
    "right:16px",
    "bottom:16px",
    "max-width:320px",
    "padding:12px 14px",
    "border-radius:12px",
    "font:600 13px/1.4 system-ui,sans-serif",
    "color:#fff",
    "background:" + (ok ? "#111" : "#991b1b"),
    "box-shadow:0 8px 24px rgba(0,0,0,.25)",
  ].join(";");
  document.documentElement.appendChild(el);
  window.setTimeout(() => el.remove(), 3500);
}

function setMenuItemLabel(el: HTMLElement, label: string): void {
  const spans = el.querySelectorAll("span");
  for (const span of spans) {
    if (span.children.length === 0 && (span.textContent?.trim().length ?? 0) > 0) {
      span.textContent = label;
      return;
    }
  }
  el.textContent = label;
}

function findOpenMenu(): Element | null {
  return (
    document.querySelector('[data-testid="Dropdown"] [role="menu"]') ||
    document.querySelector('[role="menu"]')
  );
}

function nativeMenuItems(menu: Element): HTMLElement[] {
  return [...menu.querySelectorAll('[role="menuitem"]')].filter(
    (el): el is HTMLElement =>
      el instanceof HTMLElement && !el.hasAttribute("data-contexo-menu-item"),
  );
}

function menuText(items: HTMLElement[]): string {
  return items.map((item) => item.textContent || "").join("\n");
}

function isPhotoMenu(items: HTMLElement[]): boolean {
  const text = menuText(items);
  return /copy photo link/i.test(text) || /post photo/i.test(text);
}

function isProfileMenu(items: HTMLElement[]): boolean {
  const text = menuText(items);
  return /copy link to profile/i.test(text) || /about this account/i.test(text);
}

function profileUrlFromPage(): string | null {
  const match = window.location.pathname.match(/^\/([A-Za-z0-9_]+)\/?$/);
  if (!match) return null;
  const handle = match[1];
  if (SKIP_HANDLES.has(handle.toLowerCase())) return null;
  return `https://x.com/${handle}`;
}

function profileUrlFromMenu(items: HTMLElement[]): string | null {
  const text = menuText(items);
  const match = text.match(/@([A-Za-z0-9_]+)/);
  if (match && !SKIP_HANDLES.has(match[1].toLowerCase())) {
    return `https://x.com/${match[1]}`;
  }
  return profileUrlFromPage();
}

function isShareMenu(items: HTMLElement[]): boolean {
  if (isPhotoMenu(items)) {
    return false;
  }
  const text = menuText(items);
  return (
    /copy link/i.test(text) &&
    (/share post/i.test(text) || /send via chat/i.test(text) || /bookmark to folder/i.test(text))
  );
}

function tweetBody(tweet: Element): string {
  const node = tweet.querySelector('[data-testid="tweetText"]');
  return node?.textContent?.replace(/\s+/g, " ").trim() ?? "";
}

function imageUrlFromScope(scope: Element | null): string | null {
  if (!scope) {
    return null;
  }
  const imgs = scope.querySelectorAll("img");
  const candidates: string[] = [];
  for (const img of imgs) {
    const src = img.currentSrc || img.src;
    if (!isHttpUrl(src)) continue;
    if (src.includes("/profile_images/")) continue;
    candidates.push(src);
  }
  const media = candidates.find((src) => src.includes("/media/"));
  return media ?? candidates[0] ?? null;
}

function largerProfilePhoto(src: string): string {
  return src.replace(/_(normal|mini|bigger)(\.[a-z0-9]+)$/i, "_400x400$2");
}

function profileAvatarUrl(scope: ParentNode): string | null {
  const imgs = scope.querySelectorAll('img[src*="profile_images"]');
  let best: HTMLImageElement | null = null;
  let bestArea = -1;
  for (const img of imgs) {
    if (!(img instanceof HTMLImageElement)) continue;
    const area = (img.clientWidth || 0) * (img.clientHeight || 0);
    if (area > bestArea) {
      best = img;
      bestArea = area;
    }
  }
  if (!best) return null;
  const src = best.currentSrc || best.src;
  return isHttpUrl(src) ? largerProfilePhoto(src) : null;
}

async function saveLink(sourceUrl: string, title: string, avatarUrl?: string | null): Promise<void> {
  const response = (await chrome.runtime.sendMessage({
    type: "SAVE_LINK",
    sourceUrl,
    title,
    avatarUrl: avatarUrl ?? undefined,
  })) as { ok?: boolean; error?: string; message?: string };
  if (!response?.ok) {
    throw new Error(response?.error || "Could not save to Contexo.");
  }
}

async function saveImage(sourceUrl: string): Promise<void> {
  const response = (await chrome.runtime.sendMessage({
    type: "SAVE_IMAGE",
    sourceUrl,
  })) as { ok?: boolean; error?: string; message?: string };
  if (!response?.ok) {
    throw new Error(response?.error || "Could not save the image to Contexo.");
  }
}

function labelForKind(kind: MenuKind): string {
  if (kind === "photo") return "Save image to Contexo";
  if (kind === "profile") return "Add profile to Contexo";
  if (kind === "more") return "Save profile to Contexo";
  return "Save tweet to Contexo";
}

async function saveTweet(sourceUrl: string, extractedText: string, title: string): Promise<void> {
  const response = (await chrome.runtime.sendMessage({
    type: "SAVE_TEXT",
    sourceUrl,
    extractedText,
    title,
  })) as { ok?: boolean; error?: string; message?: string };
  if (!response?.ok) {
    throw new Error(response?.error || "Could not save the tweet to Contexo.");
  }
}

function injectMenuItem(menu: Element, kind: MenuKind, tweet: Element | null): void {
  if (menu.querySelector("[data-contexo-menu-item]")) {
    return;
  }

  const sample = menu.querySelector('[role="menuitem"]') as HTMLElement | null;
  const item = sample
    ? (sample.cloneNode(true) as HTMLElement)
    : document.createElement("div");
  item.setAttribute("role", "menuitem");
  item.setAttribute("tabindex", "0");
  item.setAttribute("data-contexo-menu-item", kind);
  if (!sample) {
    item.style.cssText =
      "cursor:pointer;padding:12px 16px;font-size:15px;font-weight:700;color:inherit;";
  }

  setMenuItemLabel(item, labelForKind(kind));

  let started = false;
  const onActivate = (event: Event) => {
    event.preventDefault();
    event.stopPropagation();
    if (started) {
      return;
    }
    started = true;
    void (async () => {
      try {
        if (kind === "photo") {
            const scope =
              lastClickElement?.closest('[data-testid="tweetPhoto"]') ||
              lastClickElement?.closest('[data-testid="tweet"]') ||
              tweet;
            const imageUrl = imageUrlFromScope(scope);
            if (!imageUrl) {
              throw new Error("Could not find the image URL on this post.");
            }
            await saveImage(imageUrl);
          } else if (kind === "profile") {
            const items = nativeMenuItems(menu);
            const profileUrl = profileUrlFromMenu(items);
            if (!profileUrl || !isHttpUrl(profileUrl)) {
              throw new Error("Could not find this profile URL.");
            }
            await saveLink(
              profileUrl,
              `@${profileUrl.replace("https://x.com/", "")}`,
              profileAvatarUrl(document),
            );
          } else if (kind === "more") {
            if (!tweet) {
              throw new Error("Could not find the profile URL on this post.");
            }
            const profileUrl = profileUrlFromTweet(tweet);
            if (!profileUrl || !isHttpUrl(profileUrl)) {
              throw new Error("Could not find the profile URL on this post.");
            }
            await saveLink(
              profileUrl,
              `@${profileUrl.replace("https://x.com/", "")}`,
              profileAvatarUrl(tweet) ?? profileAvatarUrl(document),
            );
          } else {
            if (!tweet) {
              throw new Error("Could not find the tweet URL.");
            }
            const statusUrl = statusUrlFromTweet(tweet);
            if (!statusUrl || !isHttpUrl(statusUrl)) {
              throw new Error("Could not find the tweet URL.");
            }
            const body = tweetBody(tweet);
            if (!body) {
              throw new Error("This tweet has no text to save.");
            }
            const title = body.length <= 80 ? body : `${body.slice(0, 77)}...`;
            await saveTweet(statusUrl, body, title);
          }
          showSaveNotice("Added to Contexo", true);
        } catch (error) {
          const message = error instanceof Error ? error.message : "Could not save to Contexo.";
          console.error("[Contexo]", error);
          showSaveNotice(message, false);
        } finally {
          document.body.click();
        }
      })();
  };

  // X closes its menu on mousedown, so a click listener never runs.
  item.addEventListener("pointerdown", onActivate, true);
  item.addEventListener("mousedown", onActivate, true);

  menu.insertBefore(item, menu.firstChild);
}

function tryInject(): void {
  const menu = findOpenMenu();
  if (!menu || menu.querySelector("[data-contexo-menu-item]")) {
    return;
  }
  const natives = nativeMenuItems(menu);
  // Wait until X has rendered its own rows so photo menus are not mislabeled as profile.
  if (natives.length === 0) {
    return;
  }

  const tweet =
    activeTweet ||
    lastClickElement?.closest('[data-testid="tweet"]') ||
    null;

  if (isProfileMenu(natives)) {
    injectMenuItem(menu, "profile", null);
    return;
  }

  if (isPhotoMenu(natives)) {
    if (!tweet && !lastClickElement) {
      return;
    }
    injectMenuItem(menu, "photo", tweet ?? lastClickElement!);
    return;
  }

  if (isShareMenu(natives)) {
    if (!tweet) {
      return;
    }
    injectMenuItem(menu, "share", tweet);
    return;
  }

  if (!pendingMenuKind || pendingMenuKind === "photo" || pendingMenuKind === "share" || !tweet) {
    return;
  }
  injectMenuItem(menu, pendingMenuKind, tweet);
}

function onDocumentClick(event: Event): void {
  const target = event.target;
  if (!(target instanceof Element)) {
    return;
  }
  lastClickElement = target;

  const caret = target.closest('[data-testid="caret"]');
  if (caret) {
    pendingMenuKind = "more";
    activeTweet = caret.closest('[data-testid="tweet"]');
    window.setTimeout(tryInject, 0);
    return;
  }

  const share =
    target.closest('[data-testid="share"]') ||
    target.closest('[aria-label="Share post"]') ||
    target.closest('[aria-label="Share"]');
  if (share) {
    pendingMenuKind = "share";
    activeTweet = share.closest('[data-testid="tweet"]');
    window.setTimeout(tryInject, 0);
  }
}

export function installXMenuCapture(): void {
  if (!isXHost(window.location.hostname)) {
    return;
  }
  if (observer) {
    return;
  }

  document.addEventListener("click", onDocumentClick, true);
  observer = new MutationObserver(() => {
    tryInject();
  });
  observer.observe(document.documentElement, { childList: true, subtree: true });
}
