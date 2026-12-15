"use client";

import { useRef, useState } from "react";
import { createPortal } from "react-dom";

const SHOW_DELAY_MS = 350;
const EDGE_GAP = 8;

interface Tip {
  text: string;
  rect: DOMRect;
}

/**
 * Renders every native `title` hint in the app as the app's own tooltip (same surface as
 * `TooltipContent`), so browser-drawn system tooltips never break the styling. While an
 * element is hovered its `title` is parked in `data-title-hold` (which suppresses the native
 * one) and put back on leave. Delegated from one wrapper -- no per-component changes.
 */
export function TitleTooltips({ children }: { children: React.ReactNode }) {
  const [tip, setTip] = useState<Tip | null>(null);
  const active = useRef<HTMLElement | null>(null);
  const timer = useRef<number | undefined>(undefined);

  const hide = () => {
    window.clearTimeout(timer.current);
    const el = active.current;
    if (el && el.dataset.titleHold !== undefined) {
      el.setAttribute("title", el.dataset.titleHold);
      delete el.dataset.titleHold;
    }
    active.current = null;
    setTip(null);
  };

  const onPointerOver = (event: React.PointerEvent) => {
    const target = event.target instanceof Element ? event.target.closest("[title]") : null;
    if (!(target instanceof HTMLElement) || target === active.current) return;
    const text = target.getAttribute("title")?.trim();
    if (!text) return;
    hide();
    target.dataset.titleHold = target.getAttribute("title") ?? "";
    target.removeAttribute("title");
    active.current = target;
    timer.current = window.setTimeout(() => {
      if (active.current === target) setTip({ text, rect: target.getBoundingClientRect() });
    }, SHOW_DELAY_MS);
  };

  const onPointerOut = (event: React.PointerEvent) => {
    const el = active.current;
    if (el && !(event.relatedTarget instanceof Node && el.contains(event.relatedTarget))) hide();
  };

  return (
    <div
      className="contents"
      onPointerOver={onPointerOver}
      onPointerOut={onPointerOut}
      onPointerDown={hide}
      onWheel={hide}
    >
      {children}
      {tip && createPortal(<TitleTooltip tip={tip} />, document.body)}
    </div>
  );
}

function TitleTooltip({ tip }: { tip: Tip }) {
  const below = tip.rect.bottom + 48 < window.innerHeight;
  const center = Math.min(Math.max(tip.rect.left + tip.rect.width / 2, 160), window.innerWidth - 160);
  return (
    <div
      role="tooltip"
      data-slot="tooltip-content"
      style={{
        left: center,
        top: below ? tip.rect.bottom + EDGE_GAP - 2 : tip.rect.top - EDGE_GAP + 2,
        transform: below ? "translateX(-50%)" : "translate(-50%, -100%)",
      }}
      className="pointer-events-none fixed z-[100] w-max max-w-xs animate-in fade-in-0 zoom-in-95 rounded-md bg-popover px-3 py-1.5 text-xs text-popover-foreground shadow-md ring-1 ring-foreground/10"
    >
      {tip.text}
    </div>
  );
}
