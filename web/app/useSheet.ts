import { useEffect, useLayoutEffect, useRef } from "react";

// Both sheets have a persistent close button. Cart updates can replace every
// other control, including the button that currently has focus.
export function useSheet() {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const sheet = ref.current;
    if (
      sheet?.open &&
      (sheet === document.activeElement ||
        !sheet.contains(document.activeElement))
    )
      sheet.querySelector<HTMLButtonElement>("button:enabled")?.focus();
  });
  useEffect(() => {
    function wrap(event: KeyboardEvent) {
      const sheet = ref.current;
      if (
        !sheet?.open ||
        event.key !== "Tab" ||
        event.altKey ||
        event.ctrlKey ||
        event.metaKey
      )
        return;
      const stops = Array.from(
        sheet.querySelectorAll<HTMLElement>(
          "button:enabled, a[href], input:enabled, select:enabled, textarea:enabled, [tabindex]",
        ),
      ).filter(
        (el) =>
          el.tabIndex >= 0 &&
          el.getClientRects().length &&
          !el.matches(":disabled"),
      );
      if (!stops.length) return;
      // WebKit may skip buttons in its native Tab sequence.
      event.preventDefault();
      const index = stops.indexOf(document.activeElement as HTMLElement);
      const next = event.shiftKey
        ? index <= 0
          ? stops.length - 1
          : index - 1
        : (index + 1) % stops.length;
      stops[next].focus();
    }
    document.addEventListener("keydown", wrap);
    return () => document.removeEventListener("keydown", wrap);
  }, []);
  return ref;
}

export function openSheet(sheet: HTMLDialogElement) {
  sheet.showModal();
  sheet.querySelector<HTMLButtonElement>("button:enabled")?.focus();
}
