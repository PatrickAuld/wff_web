import { boolean, number } from "./attributes.js";

const tau = 2 * Math.PI;

export function slotBounds(slot: Element, outline = false): Path2D {
  const bound = Array.from(slot.children).find(el =>
    ["BoundingBox", "BoundingRoundBox", "BoundingOval", "BoundingArc"].includes(el.tagName)) ?? slot;
  const pad = outline ? number(bound, "outlinePadding") : 0;
  const w = number(bound, "width"), h = number(bound, "height");
  const x = bound === slot ? 0 : number(bound, "x"), y = bound === slot ? 0 : number(bound, "y");
  const path = new Path2D();
  if (w <= 0 || h <= 0) return path;
  if (bound.tagName === "BoundingOval") {
    path.ellipse(x + w / 2, y + h / 2, w / 2 + pad, h / 2 + pad, 0, 0, tau);
  } else if (bound.tagName === "BoundingArc") {
    const cx = number(bound, "centerX"), cy = number(bound, "centerY");
    const thickness = Math.min(number(bound, "thickness"), w / 2, h / 2);
    const start = (number(bound, "startAngle") - 90) * Math.PI / 180;
    const sweep = (number(bound, "endAngle") - number(bound, "startAngle")) * Math.PI / 180;
    const ccw = bound.getAttribute("direction") === "COUNTER_CLOCKWISE";
    const full = Math.abs(sweep) >= tau;
    const end = start + (full ? (ccw ? -tau : tau) : sweep);
    if (!sweep || thickness <= 0) return path;
    path.ellipse(cx, cy, w / 2 + pad, h / 2 + pad, 0, start, end, ccw);
    function cap(angle: number, reverse: boolean) {
      const radius = thickness / 2 + pad;
      const centerX = cx + (w / 2 - thickness / 2) * Math.cos(angle);
      const centerY = cy + (h / 2 - thickness / 2) * Math.sin(angle);
      const from = angle + (reverse ? Math.PI : 0);
      path.arc(centerX, centerY, radius, from, from + (ccw ? -Math.PI : Math.PI), ccw);
    }
    const rounded = !full && boolean(bound.getAttribute("isRoundEdge"));
    if (rounded) cap(end, false);
    path.ellipse(cx, cy, Math.max(0, w / 2 - thickness - pad), Math.max(0, h / 2 - thickness - pad), 0, end, start, !ccw);
    if (rounded) cap(start, true);
    path.closePath();
  } else {
    path.roundRect(x - pad, y - pad, w + 2 * pad, h + 2 * pad,
      bound.tagName === "BoundingRoundBox" ? Math.max(0, number(bound, "cornerRadius") + pad) : 0);
  }
  return path;
}
