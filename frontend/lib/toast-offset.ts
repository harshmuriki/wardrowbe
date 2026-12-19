'use client';

import { useEffect } from 'react';

// Fixed bars and cards along the bottom of the screen (the phone nav, the bulk-action bar,
// the upload progress card) mark themselves with this attribute; toasts sit above them.
export const TOAST_AVOID_ATTR = 'data-toast-avoid';
export const TOAST_BOTTOM_VAR = '--toast-bottom';

const GAP_PX = 8;
const MIN_BOTTOM_PX = 16;
// Sonner's toast column: full width below 600px, otherwise 356px wide around the centre.
const SONNER_MOBILE_MAX = 600;
const TOAST_HALF_WIDTH = 182;

export interface BoxLike {
  top: number;
  left: number;
  right: number;
  width: number;
  height: number;
}

// How far from the bottom edge the toast stack must start so it clears every visible
// bottom-anchored box that shares its horizontal band.
export function computeToastBottom(boxes: BoxLike[], viewportWidth: number, viewportHeight: number): number {
  const bandLeft = viewportWidth <= SONNER_MOBILE_MAX ? 0 : viewportWidth / 2 - TOAST_HALF_WIDTH;
  const bandRight = viewportWidth <= SONNER_MOBILE_MAX ? viewportWidth : viewportWidth / 2 + TOAST_HALF_WIDTH;
  let bottom = MIN_BOTTOM_PX;
  for (const box of boxes) {
    if (box.width === 0 || box.height === 0) continue;
    if (box.right <= bandLeft || box.left >= bandRight) continue;
    // Only boxes that reach into the lower half are bars to clear.
    if (box.top < viewportHeight / 2) continue;
    bottom = Math.max(bottom, viewportHeight - box.top + GAP_PX);
  }
  return Math.round(bottom);
}

function measure() {
  const boxes = Array.from(document.querySelectorAll<HTMLElement>(`[${TOAST_AVOID_ATTR}]`)).map((el) =>
    el.getBoundingClientRect()
  );
  const value = `${computeToastBottom(boxes, window.innerWidth, window.innerHeight)}px`;
  if (document.documentElement.style.getPropertyValue(TOAST_BOTTOM_VAR) !== value) {
    document.documentElement.style.setProperty(TOAST_BOTTOM_VAR, value);
  }
}

// Keeps --toast-bottom on <html> in step with whatever is pinned to the bottom of the screen.
export function useToastBottomOffset() {
  useEffect(() => {
    let frame = 0;
    const schedule = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        measure();
      });
    };
    measure();
    const mutations = new MutationObserver(schedule);
    mutations.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['class', 'style', TOAST_AVOID_ATTR],
    });
    window.addEventListener('resize', schedule);
    return () => {
      mutations.disconnect();
      window.removeEventListener('resize', schedule);
      if (frame) cancelAnimationFrame(frame);
    };
  }, []);
}
