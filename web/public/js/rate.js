// How often the page draws. Gazebo needs the processor more than the page does: while it is open, half as often.
export const rate = { fps: 60, gazebo(open) { this.fps = open ? 30 : 60; } };

// The screen may ask 165 times a second. Says yes only when a picture is due.
export function due() {
  let next = 0;
  return now => {
    if (now < next) return false;
    next = Math.max(next + 1000 / rate.fps, now);
    return true;
  };
}
