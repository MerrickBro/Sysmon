// --== VARIABLES ==--

const fs = require("fs");
const path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "ui", "app.js"), "utf8").replace(/\r\n/g, "\n");
const body = src.match(/const SCROLL_STAGE[^\n]*\n/)[0] + src.match(/function stageSize\([\s\S]*?\n}\n/)[0];
const stageSize = new Function(`${body}; return stageSize;`)();

// -= Check one window size =-
function check(iw, ih, fill, w, h) {
  const s = stageSize(iw, ih, fill);
  if (s.w !== w || s.h !== h) throw new Error(`${iw}x${ih} fill=${fill}: got ${s.w}x${s.h}, want ${w}x${h}`);
  if (s.w * s.k > iw + 0.5 || s.h * s.k > ih + 0.5) throw new Error(`${iw}x${ih}: stage spills out of the window`);
}


// --== SIZES ==--

check(1920, 1080, true, 1920, 1080);
check(3840, 2160, true, 1920, 1080);
check(2560, 1600, true, 1920, 1200);
check(3440, 1440, true, 2580, 1080);
check(5120, 1440, true, 3840, 1080);
check(1280, 1024, true, 1920, 1440);
check(1080, 1920, true, 1920, 1440);
check(3440, 1440, false, 1920, 1080);
check(2560, 1600, false, 1920, 1080);

// -= Check a scrolling or phone layout: width fits, height may run past the window =-
function lay(iw, ih, mode, want, w) {
  const s = stageSize(iw, ih, true, mode);
  if ((s.lay || "") !== want) throw new Error(`${iw}x${ih} ${mode}: got layout ${s.lay || "none"}, want ${want || "none"}`);
  if (want && (s.w !== w || Math.abs(s.w * s.k - iw) > 0.5 || s.h * s.k < ih - 0.5)) throw new Error(`${iw}x${ih} ${mode}: stage ${s.w}x${s.h} at ${s.k} does not fill the width`);
}

lay(1366, 768, "scroll", "scroll", 1560);
lay(1280, 720, "scroll", "scroll", 1560);
lay(1920, 1080, "scroll", "", 0);
lay(1600, 900, "scroll", "", 0);
lay(1366, 768, "", "", 0);
lay(390, 844, "phone", "phone", 800);
lay(1920, 1080, "phone", "", 0);
lay(1280, 800, "phone", "scroll", 1560);
console.log("STAGE SIZE OK");
