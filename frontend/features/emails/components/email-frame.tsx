// Copyright (c) 2026 Cloudflare, Inc.
// Licensed under the Apache 2.0 license found in the LICENSE file or at:
//     https://opensource.org/licenses/Apache-2.0
"use client";
import { useTheme } from "@/providers/theme-provider";
import DOMPurify from "dompurify";
import { useMemo } from "react";

// any color the email sets itself: inline `color:` / `background:`, `bgcolor=` / `color=` attributes, `<font color>`
const OWN_COLORS = /\b(?:color|background)(?:-color)?\s*:|\b(?:bg)?color\s*=/i;

interface EmailIframeProps {
  body: string;
}

/**
 * Renders email HTML inside a sandboxed iframe that fills its parent's
 * height (the caller is expected to give it a sized container) and scrolls
 * internally, rather than trying to measure and report its own content
 * height back to the parent -- that required a postMessage round-trip
 * from inside a cross-origin sandbox, which turned out to race badly
 * against dialog-open transitions and container visibility changes.
 *
 * Security model:
 * - DOMPurify sanitises the HTML before injection.
 * - The iframe sandbox does NOT include `allow-same-origin`, so even if
 *   DOMPurify has a bypass the attacker's code runs in an opaque origin
 *   with no access to the parent page's cookies, DOM, or API.
 * - A strict CSP meta tag blocks every external load inside the iframe
 *   (images and CSS backgrounds included), so tracking pixels never fire;
 *   web images are drawn as placeholders (`placeholdWebImage`). The
 *   email's own <style> is kept: it can't fetch anything either.
 *
 * Page defaults follow the app theme: transparent over the viewer's card, with
 * the browser's scheme-aware system colors (CanvasText, LinkText, GrayText).
 * An email that sets colors of its own was designed against a white page, so it
 * gets one -- its gray text would vanish on dark. Inline styles are never changed.
 */
const BLANK_IMAGE = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
const WEB_IMAGE_ICON =
  "data:image/svg+xml," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#888" stroke-width="1.5">' +
      '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="m21 17-5-5-9 8"/></svg>'
  );

/**
 * A web image is never fetched (it would tell the sender the email was opened, and this app runs offline):
 * it becomes a dashed placeholder at its intended size, its address in the tooltip.
 */
function placeholdWebImage(node: Element) {
  if (node.tagName !== "IMG") return;
  const src = node.getAttribute("src") ?? "";
  if (!/^(https?:)?\/\//i.test(src)) return;
  const alt = node.getAttribute("alt");
  node.setAttribute("data-web-src", src);
  node.setAttribute("title", `${alt ? `${alt} -- ` : ""}image from the web, not loaded: ${src}`);
  node.setAttribute("src", BLANK_IMAGE);
  node.removeAttribute("srcset");
}

export default function EmailIframe({ body }: EmailIframeProps) {
  // Rendered as a `srcDoc` prop rather than assigned in an effect: the iframe
  // then enters the DOM with its document already set, as a single navigation.
  // Assigning `iframe.srcdoc` post-mount first commits about:blank and then
  // navigates to the srcdoc, and when that second navigation lands mid
  // dialog-open the compositor can keep showing the stale blank frame -- the
  // document loads but the pane paints white.
  const { resolvedTheme } = useTheme();
  const srcDoc = useMemo(() => {
    if (!body) return undefined;

    DOMPurify.addHook("afterSanitizeAttributes", placeholdWebImage);
    const cleanBody = DOMPurify.sanitize(body, {
      USE_PROFILES: { html: true },
      ADD_TAGS: ["style"],
      ADD_ATTR: ["target"],
      FORCE_BODY: true,
    });
    DOMPurify.removeHook("afterSanitizeAttributes");

    // Use srcdoc so the iframe is truly sandboxed (no same-origin access).
    // We can't use doc.write() because that requires allow-same-origin.
    const scheme = OWN_COLORS.test(cleanBody) ? "light" : resolvedTheme;
    return `<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data: cid:; script-src 'unsafe-inline';">
<style>
* { box-sizing: border-box; }
html {
	background: ${scheme === "light" && resolvedTheme === "dark" ? "#ffffff" : "transparent"};
	color-scheme: ${scheme};
}
body {
	font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
	font-size: 14px;
	line-height: 1.6;
	color: CanvasText;
	background: transparent;
	padding: 24px;
	margin: 0;
	word-wrap: break-word;
	overflow-wrap: break-word;
}
[style*="position: fixed"], [style*="position:fixed"], [style*="position: absolute"], [style*="position:absolute"] {
	position: relative !important;
}
a { color: LinkText; }
img { max-width: 100%; height: auto; }
img[data-web-src] {
	min-width: 40px;
	min-height: 28px;
	outline: 1px dashed color-mix(in srgb, CanvasText 35%, transparent);
	outline-offset: -1px;
	background: color-mix(in srgb, CanvasText 6%, transparent) url("${WEB_IMAGE_ICON}") center / 20px no-repeat;
}
blockquote {
	border-left: 3px solid color-mix(in srgb, CanvasText 25%, transparent);
	padding-left: 1em;
	margin-left: 0;
	color: GrayText;
}
pre {
	background: color-mix(in srgb, CanvasText 8%, transparent);
	padding: 12px;
	border-radius: 6px;
	overflow-x: auto;
	font-size: 13px;
}
table { border-collapse: collapse; max-width: 100%; }
td, th { padding: 4px 8px; }
p { margin: 4px 0; }
h1, h2, h3 { margin: 8px 0 4px; }
ul, ol { padding-left: 20px; margin: 4px 0; }
</style>
</head>
<body>${cleanBody}</body>
</html>`;
  }, [body, resolvedTheme]);

  return (
    <iframe
      srcDoc={srcDoc}
      className="block w-full border-0 h-full"
      sandbox="allow-scripts allow-popups allow-top-navigation-by-user-activation"
      title="Email content"
    />
  );
}
