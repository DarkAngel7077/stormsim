/*
 * StormSim in-browser engine (engine.js) - zero dependencies.
 *
 * A JavaScript port of the StormSim Python package so the web page also works as a
 * 100% static site (GitHub Pages) with no server. It provides:
 *
 *   StormSimEngine.CONFIG             the same page config the Python server injects
 *   StormSimEngine.fieldcalc(tool, p) the same payload as POST /api/fieldcalc/<tool>
 *   StormSimEngine.compare(p)         the same payload as POST /api/compare
 *
 * Everything here is a SIMULATED planning & training tool. The town, the storm and
 * the damage are synthetic (made up by the computer); results show how crew plans
 * compare with each other inside this model, not what would happen on a real system.
 * The field math is an educational/reference port of stormsim.fieldcalc - see the
 * DISCLAIMER below; never use it for live field decisions.
 *
 * Fidelity to Python (stormsim.grid / storm / engine / dispatch / metrics / scenario):
 *   - Random numbers: this file re-implements CPython's random.Random exactly
 *     (MT19937, seeded from a string via SHA-512 just like random.seed(str)),
 *     plus random(), uniform(), randint(), choices() and sample() as CPython 3.10+
 *     implements them. So the synthetic grids and storms are the same ones Python
 *     builds for the same seed.
 *   - Rounding: Python's round() (round-half-even on the exact binary value) and
 *     "%.Nf" / "%g" formatting are emulated.
 *   - Floating point: Math.cos/sin/exp/hypot in a browser may differ from the C
 *     library Python uses in the last bit, and Python 3.12+ sums floats with
 *     compensated summation. Results therefore match Python to many decimal places
 *     (and normally exactly after rounding), but bit-for-bit equality is NOT
 *     guaranteed on every platform. Plan ranking and ordering come out the same.
 *
 * Loadable in browsers (window.StormSimEngine) and under node / gjs for tests
 * (globalThis.StormSimEngine, and module.exports when defined).
 */
(function (root) {
  "use strict";

  var VERSION = "0.3.0";

  /* The page config: identical to what stormsim.web injects into index.html. */
  var CONFIG = {
    "version": "0.3.0",
    "tools": {
      "sag": {
        "title": "Wire Sag",
        "blurb": "How far a wire droops in the middle of a level span, or how tight it is pulled.",
        "fields": [
          {"name": "mode", "label": "What do you want to find?", "kind": "choice", "default": "sag", "choices": [["sag", "Find the sag"], ["tension", "Find the tension"]], "required": true, "help": "", "show_if": null},
          {"name": "span", "label": "Span length (pole to pole)", "unit": "feet", "kind": "number", "default": 300, "required": true, "help": "", "show_if": null},
          {"name": "weight", "label": "Wire weight", "unit": "pounds per foot", "kind": "number", "default": 0.5, "required": true, "help": "From the conductor data sheet.", "show_if": null},
          {"name": "tension", "label": "Pulling tension", "unit": "pounds", "kind": "number", "default": 1000, "required": true, "help": "", "show_if": {"mode": "sag"}},
          {"name": "sag", "label": "Measured sag", "unit": "feet", "kind": "number", "default": 5.6, "required": true, "help": "", "show_if": {"mode": "tension"}}
        ]
      },
      "voltage-drop": {
        "title": "Voltage Drop",
        "blurb": "How much voltage is lost along a run of wire to the load.",
        "fields": [
          {"name": "phases", "label": "Service type", "kind": "choice", "default": 1, "choices": [[1, "Single-phase"], [3, "Three-phase"]], "required": true, "help": "", "show_if": null},
          {"name": "current", "label": "Load current", "unit": "amps", "kind": "number", "default": 100, "required": true, "help": "", "show_if": null},
          {"name": "length", "label": "Length of run (one way)", "unit": "feet", "kind": "number", "default": 150, "required": true, "help": "", "show_if": null},
          {"name": "r", "label": "Wire resistance", "unit": "ohms per 1,000 feet", "kind": "number", "default": 0.2, "required": true, "help": "From the conductor data sheet.", "show_if": null},
          {"name": "x", "label": "Wire reactance", "unit": "ohms per 1,000 feet", "kind": "number", "default": 0.05, "required": false, "help": "Leave blank or 0 if you don't know it.", "show_if": null},
          {"name": "pf", "label": "Power factor", "unit": "0 to 1", "kind": "number", "default": 0.9, "required": true, "help": "1 for heaters and lights; about 0.8 to 0.9 for motors.", "show_if": null},
          {"name": "voltage", "label": "System voltage", "unit": "volts", "kind": "number", "default": 240, "required": true, "help": "Line-to-line for three-phase.", "show_if": null}
        ]
      },
      "fault-current": {
        "title": "Fault Current",
        "blurb": "The most current a short circuit right at the transformer could draw (worst case).",
        "fields": [
          {"name": "phases", "label": "Transformer type", "kind": "choice", "default": 1, "choices": [[1, "Single-phase"], [3, "Three-phase"]], "required": true, "help": "", "show_if": null},
          {"name": "kva", "label": "Transformer size", "unit": "kVA", "kind": "number", "default": 50, "required": true, "help": "", "show_if": null},
          {"name": "voltage", "label": "Secondary voltage", "unit": "volts", "kind": "number", "default": 240, "required": true, "help": "Line-to-line for three-phase.", "show_if": null},
          {"name": "impedance", "label": "Nameplate impedance", "unit": "percent", "kind": "number", "default": 2.0, "required": true, "help": "Printed on the nameplate as %Z.", "show_if": null}
        ]
      },
      "transformer": {
        "title": "Transformer Size",
        "blurb": "Which standard transformer size covers a load, and its full-load amps.",
        "fields": [
          {"name": "phases", "label": "Transformer type", "kind": "choice", "default": 1, "choices": [[1, "Single-phase"], [3, "Three-phase"]], "required": true, "help": "", "show_if": null},
          {"name": "load_kw", "label": "Connected load", "unit": "kW", "kind": "number", "default": 40, "required": true, "help": "", "show_if": null},
          {"name": "secondary_v", "label": "Secondary voltage", "unit": "volts", "kind": "number", "default": 240, "required": true, "help": "", "show_if": null},
          {"name": "pf", "label": "Power factor", "unit": "0 to 1", "kind": "number", "default": 0.9, "required": true, "help": "", "show_if": null},
          {"name": "demand_factor", "label": "Demand factor", "unit": "0 to 1", "kind": "number", "default": 1.0, "required": true, "help": "1 means everything runs at once. Lower if loads take turns.", "show_if": null},
          {"name": "growth_pct", "label": "Room for growth", "unit": "percent", "kind": "number", "default": 0, "required": false, "help": "", "show_if": null},
          {"name": "primary_v", "label": "Primary voltage (optional)", "unit": "volts", "kind": "number", "default": 7200, "required": false, "help": "Fill in to also see primary amps.", "show_if": null}
        ]
      },
      "sling": {
        "title": "Sling & Rigging Load",
        "blurb": "How hard each sling leg is pulled, based on the load and the sling angle.",
        "fields": [
          {"name": "load", "label": "Total load weight", "unit": "pounds", "kind": "number", "default": 2000, "required": true, "help": "", "show_if": null},
          {"name": "angle", "label": "Sling angle from horizontal", "unit": "degrees (30 to 90)", "kind": "number", "default": 60, "required": true, "help": "90 means straight up and down. Flatter angles pull much harder.", "show_if": null},
          {"name": "legs", "label": "Number of legs carrying the load", "unit": "1 to 4", "kind": "int", "default": 2, "required": true, "help": "", "show_if": null},
          {"name": "wll", "label": "Rated capacity of one leg (optional)", "unit": "pounds", "kind": "number", "default": 4000, "required": false, "help": "The working load limit on the sling tag.", "show_if": null}
        ]
      },
      "mad": {
        "title": "Safe Approach Distance",
        "blurb": "Minimum approach distance from OSHA Table R-6 (training snapshot, up to 72.5 kV).",
        "fields": [
          {"name": "kv", "label": "Line voltage (phase to phase)", "unit": "kV", "kind": "number", "default": 12.47, "required": true, "help": "For example 12.47, 13.2 or 34.5.", "show_if": null}
        ]
      }
    },
    "presets": {"light-wind": {"label": "Light Wind Callout", "storm": "wind", "severity": "light"}, "major-windstorm": {"label": "Major Windstorm", "storm": "wind", "severity": "severe"}, "heavy-ice": {"label": "Heavy Ice Storm", "storm": "ice", "severity": "severe"}},
    "default_preset": "major-windstorm",
    "limits": {"line_crews": {"min": 1, "max": 20, "default": 4}, "tree_crews": {"min": 0, "max": 15, "default": 2}, "assessment_crews": {"min": 0, "max": 10, "default": 2}, "seeds": {"min": 1, "max": 5, "default": 3}},
    "disclaimer": "SAFETY NOTICE: stormsim.fieldcalc is an EDUCATIONAL / REFERENCE tool only. Its results are textbook approximations. They must NOT replace stamped engineering calculations, your utility's construction and work-practice standards, manufacturer ratings, or the current OSHA (29 CFR 1910.269, 1926 Subpart V) and NESC tables in the field. Never use it to make live-line, clearance, rigging or protection decisions. A qualified person must verify every number against the governing documents."
  };

  // ------------------------------------------------------------------ errors
  function InputError(message) {
    var err = new Error(message);
    err.name = "InputError";
    err.friendly = true;
    return err;
  }
  function FieldCalcError(message) {
    var err = new Error(message);
    err.name = "FieldCalcError";
    err.fieldcalc = true;
    return err;
  }

  // ------------------------------------------------- Python number emulation
  /* Python's "%.{n}f" formatting: exact decimal value, ties to even. */
  function pyFixed(x, n) {
    if (x !== x) { return "nan"; }
    if (x === Infinity) { return "inf"; }
    if (x === -Infinity) { return "-inf"; }
    var s = x.toFixed(n);                 // exact, but ties go away from zero
    if (Math.abs(x) >= 1e21) { return s; }
    var t = x * Math.pow(2, n + 1);       // exact (power-of-two scaling)
    if (Number.isInteger(t) && Math.abs(t % 2) === 1) {
      // x * 10^n is exactly halfway: Python rounds to the even neighbour.
      var last = s.charCodeAt(s.length - 1) - 48;
      if (last % 2 === 1) { s = decrementLastDigit(s); }
    }
    return s;
  }
  function decrementLastDigit(s) {
    var neg = s.charAt(0) === "-";
    var body = neg ? s.slice(1) : s;
    var chars = body.split("");
    for (var i = chars.length - 1; i >= 0; i--) {
      if (chars[i] === ".") { continue; }
      if (chars[i] === "0") { chars[i] = "9"; continue; }
      chars[i] = String.fromCharCode(chars[i].charCodeAt(0) - 1);
      break;
    }
    var out = chars.join("");
    if (out.length > 1 && out.charAt(0) === "0" && out.charAt(1) !== ".") { out = out.slice(1); }
    return (neg ? "-" : "") + out;
  }
  /* Python's round(x, n) for floats. */
  var POW10 = [1, 10, 100, 1000, 10000, 100000, 1e6, 1e7, 1e8, 1e9];
  function pyRound(x, n) {
    if (!isFinite(x)) { return x; }
    n = n || 0;
    // Fast path: when x*10^n is clearly not near a .5 boundary, Math.round picks the same
    // integer as Python and integer/10^n is the correctly rounded double Python returns.
    var p = POW10[n];
    if (p !== undefined) {
      var y = x * p;
      if (Math.abs(y) < 1e15) {
        var frac = y - Math.floor(y);
        if (Math.abs(frac - 0.5) > 1e-6) { return Math.round(y) / p; }
      }
    }
    return parseFloat(pyFixed(x, n));
  }
  /* Python's round(x) -> int (half to even). */
  function pyRoundInt(x) {
    var r = Math.round(x);
    if (Math.abs(x % 1) === 0.5) { r = 2 * Math.round(x / 2); }
    return r === 0 ? 0 : r;
  }
  function stripZeros(text) {
    if (text.indexOf(".") < 0) { return text; }
    return text.replace(/0+$/, "").replace(/\.$/, "");
  }
  /* Python's format(x, ".{p}g"). */
  function pyG(x, p) {
    if (p === undefined) { p = 6; }
    if (x === 0) { return (1 / x < 0) ? "-0" : "0"; }
    if (!isFinite(x)) { return pyFixed(x, 0); }
    var e = x.toExponential(p - 1);
    var exp = parseInt(e.slice(e.indexOf("e") + 1), 10);
    if (exp >= -4 && exp < p) { return stripZeros(pyFixed(x, p - 1 - exp)); }
    var mant = stripZeros(e.slice(0, e.indexOf("e")));
    var ae = Math.abs(exp);
    return mant + "e" + (exp < 0 ? "-" : "+") + (ae < 10 ? "0" : "") + ae;
  }
  /* stormsim.fieldcalc.result.fmt */
  function fmt(x) {
    if (typeof x === "boolean") { return x ? "True" : "False"; }
    if (Number.isInteger(x) && Math.abs(x) < 1e15) { return String(x === 0 ? 0 : x); }
    var text = pyG(x, 6);
    if (text.indexOf("e") >= 0) { text = stripZeros(pyFixed(x, 6)); }
    return text;
  }
  /* Python's format(x, ",.{n}f"). */
  function pyGrouped(x, n) {
    var s = pyFixed(x, n || 0);
    var neg = s.charAt(0) === "-";
    if (neg) { s = s.slice(1); }
    var dot = s.indexOf(".");
    var whole = dot < 0 ? s : s.slice(0, dot);
    var frac = dot < 0 ? "" : s.slice(dot);
    whole = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    return (neg ? "-" : "") + whole + frac;
  }
  /* repr() of a value as the fieldcalc error messages show it. */
  function pyRepr(v) {
    if (v === null || v === undefined) { return "None"; }
    if (typeof v === "boolean") { return v ? "True" : "False"; }
    if (typeof v === "number") {
      if (Number.isInteger(v)) { return String(v); }
      return String(v);
    }
    return "'" + String(v) + "'";
  }
  /* Python's float(str) (accepts "1e3", " 7 ", "1_000", "inf", "nan"). */
  function pyFloat(text) {
    var t = String(text).trim();
    if (/^[+-]?(inf|infinity)$/i.test(t)) { return t.charAt(0) === "-" ? -Infinity : Infinity; }
    if (/^[+-]?nan$/i.test(t)) { return NaN; }
    var digits = "\\d(?:_?\\d)*";
    var re = new RegExp("^[+-]?(?:" + digits + "(?:\\.(?:" + digits + ")?)?|\\.(?:" + digits + "))(?:[eE][+-]?" + digits + ")?$");
    if (!re.test(t)) { return null; }
    return Number(t.replace(/_/g, ""));
  }
  function isNum(v) { return typeof v === "number"; }
  function sum(arr) { var s = 0; for (var i = 0; i < arr.length; i++) { s += arr[i]; } return s; }

  // ---------------------------------------------------------------- SHA-512
  /* Minimal SHA-512 (needed to seed random.Random from a string the way CPython does). */
  var SHA512_K = null;
  function sha512(bytes) {
    var B = BigInt, MASK = B("0xffffffffffffffff");
    if (!SHA512_K) {
      SHA512_K = [
        "428a2f98d728ae22", "7137449123ef65cd", "b5c0fbcfec4d3b2f", "e9b5dba58189dbbc", "3956c25bf348b538",
        "59f111f1b605d019", "923f82a4af194f9b", "ab1c5ed5da6d8118", "d807aa98a3030242", "12835b0145706fbe",
        "243185be4ee4b28c", "550c7dc3d5ffb4e2", "72be5d74f27b896f", "80deb1fe3b1696b1", "9bdc06a725c71235",
        "c19bf174cf692694", "e49b69c19ef14ad2", "efbe4786384f25e3", "0fc19dc68b8cd5b5", "240ca1cc77ac9c65",
        "2de92c6f592b0275", "4a7484aa6ea6e483", "5cb0a9dcbd41fbd4", "76f988da831153b5", "983e5152ee66dfab",
        "a831c66d2db43210", "b00327c898fb213f", "bf597fc7beef0ee4", "c6e00bf33da88fc2", "d5a79147930aa725",
        "06ca6351e003826f", "142929670a0e6e70", "27b70a8546d22ffc", "2e1b21385c26c926", "4d2c6dfc5ac42aed",
        "53380d139d95b3df", "650a73548baf63de", "766a0abb3c77b2a8", "81c2c92e47edaee6", "92722c851482353b",
        "a2bfe8a14cf10364", "a81a664bbc423001", "c24b8b70d0f89791", "c76c51a30654be30", "d192e819d6ef5218",
        "d69906245565a910", "f40e35855771202a", "106aa07032bbd1b8", "19a4c116b8d2d0c8", "1e376c085141ab53",
        "2748774cdf8eeb99", "34b0bcb5e19b48a8", "391c0cb3c5c95a63", "4ed8aa4ae3418acb", "5b9cca4f7763e373",
        "682e6ff3d6b2b8a3", "748f82ee5defb2fc", "78a5636f43172f60", "84c87814a1f0ab72", "8cc702081a6439ec",
        "90befffa23631e28", "a4506cebde82bde9", "bef9a3f7b2c67915", "c67178f2e372532b", "ca273eceea26619c",
        "d186b8c721c0c207", "eada7dd6cde0eb1e", "f57d4f7fee6ed178", "06f067aa72176fba", "0a637dc5a2c898a6",
        "113f9804bef90dae", "1b710b35131c471b", "28db77f523047d84", "32caab7b40c72493", "3c9ebe0a15c9bebc",
        "431d67c49c100d4c", "4cc5d4becb3e42b6", "597f299cfc657e2a", "5fcb6fab3ad6faec", "6c44198c4a475817"
      ].map(function (h) { return B("0x" + h); });
    }
    var K = SHA512_K;
    var H = ["6a09e667f3bcc908", "bb67ae8584caa73b", "3c6ef372fe94f82b", "a54ff53a5f1d36f1",
             "510e527fade682d1", "9b05688c2b3e6c1f", "1f83d9abfb41bd6b", "5be0cd19137e2179"]
      .map(function (h) { return B("0x" + h); });
    var len = bytes.length;
    var padLen = ((len + 17 + 127) >> 7) << 7;
    var msg = new Uint8Array(padLen);
    msg.set(bytes);
    msg[len] = 0x80;
    var bitLen = len * 8;
    for (var i = 0; i < 6; i++) { msg[padLen - 1 - i] = Math.floor(bitLen / Math.pow(256, i)) & 0xff; }
    var N64 = B(64), b8 = B(8);
    function rotr(x, n) { var bn = B(n); return ((x >> bn) | (x << (N64 - bn))) & MASK; }
    var W = new Array(80);
    for (var off = 0; off < padLen; off += 128) {
      for (var t = 0; t < 16; t++) {
        var w = B(0);
        for (var j = 0; j < 8; j++) { w = (w << b8) | B(msg[off + t * 8 + j]); }
        W[t] = w;
      }
      for (t = 16; t < 80; t++) {
        var s0 = rotr(W[t - 15], 1) ^ rotr(W[t - 15], 8) ^ (W[t - 15] >> B(7));
        var s1 = rotr(W[t - 2], 19) ^ rotr(W[t - 2], 61) ^ (W[t - 2] >> B(6));
        W[t] = (W[t - 16] + s0 + W[t - 7] + s1) & MASK;
      }
      var a = H[0], b = H[1], c = H[2], d = H[3], e = H[4], f = H[5], g = H[6], h = H[7];
      for (t = 0; t < 80; t++) {
        var S1 = rotr(e, 14) ^ rotr(e, 18) ^ rotr(e, 41);
        var ch = (e & f) ^ ((~e & MASK) & g);
        var t1 = (h + S1 + ch + K[t] + W[t]) & MASK;
        var S0 = rotr(a, 28) ^ rotr(a, 34) ^ rotr(a, 39);
        var maj = (a & b) ^ (a & c) ^ (b & c);
        var t2 = (S0 + maj) & MASK;
        h = g; g = f; f = e; e = (d + t1) & MASK; d = c; c = b; b = a; a = (t1 + t2) & MASK;
      }
      H[0] = (H[0] + a) & MASK; H[1] = (H[1] + b) & MASK; H[2] = (H[2] + c) & MASK; H[3] = (H[3] + d) & MASK;
      H[4] = (H[4] + e) & MASK; H[5] = (H[5] + f) & MASK; H[6] = (H[6] + g) & MASK; H[7] = (H[7] + h) & MASK;
    }
    var out = new Uint8Array(64), FF = B(255);
    for (i = 0; i < 8; i++) {
      for (j = 0; j < 8; j++) { out[i * 8 + j] = Number((H[i] >> B(56 - 8 * j)) & FF); }
    }
    return out;
  }
  function utf8(str) {
    var out = [];
    for (var i = 0; i < str.length; i++) {
      var c = str.charCodeAt(i);
      if (c < 0x80) { out.push(c); }
      else if (c < 0x800) { out.push(0xc0 | (c >> 6), 0x80 | (c & 63)); }
      else { out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63)); }
    }
    return out;
  }

  // ----------------------------------------------------- CPython random.Random
  /* An exact port of CPython's Mersenne Twister and the random.Random methods used. */
  function PyRandom(seedText) {
    this.mt = new Uint32Array(624);
    this.mti = 625;
    var bytes = utf8(seedText);
    var digest = sha512(bytes);
    var all = bytes.concat(Array.prototype.slice.call(digest));
    // int.from_bytes(all, "big") split into 32-bit words, least significant first.
    var key = [];
    for (var end = all.length; end > 0; end -= 4) {
      var w = 0;
      for (var k = Math.max(0, end - 4); k < end; k++) { w = (w * 256 + all[k]) >>> 0; }
      key.push(w);
    }
    while (key.length > 1 && key[key.length - 1] === 0) { key.pop(); }
    this.initByArray(key);
  }
  PyRandom.prototype.initGenrand = function (s) {
    var mt = this.mt;
    mt[0] = s >>> 0;
    for (var i = 1; i < 624; i++) {
      var prev = mt[i - 1] ^ (mt[i - 1] >>> 30);
      mt[i] = (Math.imul(1812433253, prev) + i) >>> 0;
    }
    this.mti = 624;
  };
  PyRandom.prototype.initByArray = function (key) {
    var mt = this.mt, n = 624, len = key.length;
    this.initGenrand(19650218);
    var i = 1, j = 0, k = n > len ? n : len;
    for (; k; k--) {
      var prev = mt[i - 1] ^ (mt[i - 1] >>> 30);
      mt[i] = ((mt[i] ^ Math.imul(prev, 1664525)) + key[j] + j) >>> 0;
      i++; j++;
      if (i >= n) { mt[0] = mt[n - 1]; i = 1; }
      if (j >= len) { j = 0; }
    }
    for (k = n - 1; k; k--) {
      prev = mt[i - 1] ^ (mt[i - 1] >>> 30);
      mt[i] = ((mt[i] ^ Math.imul(prev, 1566083941)) - i) >>> 0;
      i++;
      if (i >= n) { mt[0] = mt[n - 1]; i = 1; }
    }
    mt[0] = 0x80000000;
  };
  PyRandom.prototype.genrandUint32 = function () {
    var mt = this.mt, y, kk;
    if (this.mti >= 624) {
      for (kk = 0; kk < 624 - 397; kk++) {
        y = (mt[kk] & 0x80000000) | (mt[kk + 1] & 0x7fffffff);
        mt[kk] = mt[kk + 397] ^ (y >>> 1) ^ ((y & 1) ? 0x9908b0df : 0);
      }
      for (; kk < 623; kk++) {
        y = (mt[kk] & 0x80000000) | (mt[kk + 1] & 0x7fffffff);
        mt[kk] = mt[kk + (397 - 624)] ^ (y >>> 1) ^ ((y & 1) ? 0x9908b0df : 0);
      }
      y = (mt[623] & 0x80000000) | (mt[0] & 0x7fffffff);
      mt[623] = mt[396] ^ (y >>> 1) ^ ((y & 1) ? 0x9908b0df : 0);
      this.mti = 0;
    }
    y = mt[this.mti++];
    y ^= (y >>> 11);
    y ^= (y << 7) & 0x9d2c5680;
    y ^= (y << 15) & 0xefc60000;
    y ^= (y >>> 18);
    return y >>> 0;
  };
  PyRandom.prototype.random = function () {
    var a = this.genrandUint32() >>> 5, b = this.genrandUint32() >>> 6;
    return (a * 67108864.0 + b) * (1.0 / 9007199254740992.0);
  };
  PyRandom.prototype.uniform = function (a, b) { return a + (b - a) * this.random(); };
  PyRandom.prototype.getrandbits = function (k) {
    if (k <= 0) { return 0; }
    return this.genrandUint32() >>> (32 - k);   // k <= 32 is all this engine needs
  };
  PyRandom.prototype.randbelow = function (n) {
    var k = 32 - Math.clz32(n);                   // n.bit_length()
    var r = this.getrandbits(k);
    while (r >= n) { r = this.getrandbits(k); }
    return r;
  };
  PyRandom.prototype.randint = function (a, b) { return a + this.randbelow(b - a + 1); };
  PyRandom.prototype.choicesWeighted = function (population, weights) {
    var cum = [], acc = 0;
    for (var i = 0; i < weights.length; i++) { acc += weights[i]; cum.push(acc); }
    var x = this.random() * (cum[cum.length - 1] + 0.0);
    var lo = 0, hi = population.length - 1;        // bisect_right(cum, x, 0, n - 1)
    while (lo < hi) { var mid = (lo + hi) >> 1; if (x < cum[mid]) { hi = mid; } else { lo = mid + 1; } }
    return population[lo];
  };
  PyRandom.prototype.sample = function (population, k) {
    var n = population.length, result = new Array(k), i, j;
    var setsize = 21;
    if (k > 5) { setsize += Math.pow(4, Math.ceil(Math.log(k * 3) / Math.log(4))); }
    if (n <= setsize) {
      var pool = population.slice();
      for (i = 0; i < k; i++) {
        j = this.randbelow(n - i);
        result[i] = pool[j];
        pool[j] = pool[n - i - 1];
      }
    } else {
      var selected = {};
      for (i = 0; i < k; i++) {
        j = this.randbelow(n);
        while (selected[j]) { j = this.randbelow(n); }
        selected[j] = true;
        result[i] = population[j];
      }
    }
    return result;
  };

  // ======================================================================
  // Field math (port of stormsim.fieldcalc)
  // ======================================================================
  var DISCLAIMER = CONFIG.disclaimer;

  function number(name, value) {
    if (typeof value !== "number") {
      throw FieldCalcError(name + " must be a number, got " + (value === null ? "NoneType" : typeof value) + " " + pyRepr(value));
    }
    if (!isFinite(value)) { throw FieldCalcError(name + " must be a finite number, got " + pyRepr(value)); }
    return value;
  }
  function positive(name, value) {
    var v = number(name, value);
    if (v <= 0) { throw FieldCalcError(name + " must be greater than 0, got " + fmt(v)); }
    return v;
  }
  function nonNegative(name, value) {
    var v = number(name, value);
    if (v < 0) { throw FieldCalcError(name + " must be 0 or more, got " + fmt(v)); }
    return v;
  }
  function inRange(name, value, lo, hi, loInclusive) {
    if (loInclusive === undefined) { loInclusive = true; }
    var v = number(name, value);
    var okLo = loInclusive ? v >= lo : v > lo;
    if (!okLo || v > hi) {
      throw FieldCalcError(name + " must be within " + (loInclusive ? "[" : "(") + fmt(lo) + ", " + fmt(hi) + "], got " + fmt(v));
    }
    return v;
  }
  function phasesArg(value) {
    if (value !== 1 && value !== 3) { throw FieldCalcError("phases must be 1 or 3, got " + pyRepr(value)); }
    return value;
  }
  function result(name, value, units, formula, reference, inputs, extra, warnings) {
    return { name: name, value: value, units: units, formula: formula, reference: reference,
             inputs: inputs || {}, extra: extra || {}, warnings: warnings || [] };
  }
  function displayValue(r) {
    if (Object.prototype.hasOwnProperty.call(r.extra, "display")) { return String(r.extra.display); }
    if (r.value === null || r.value === undefined) { return "n/a"; }
    return fmt(r.value) + " " + r.units;
  }

  // ---- sag.py
  var SAG_RATIO_WARN = 0.05;
  var SAG_REFERENCE = (
    "Parabolic approximation of the catenary for a level span: D = wS^2/(8H), " +
    "L = S + 8D^2/(3S), T_support ~ H + wD. See e.g. Southwire Overhead " +
    "Conductor Manual (sag-tension chapter) or any transmission/distribution " +
    "line design text. Level span, single loading condition; not a substitute " +
    "for manufacturer sag-tension charts."
  );
  function catenarySag(w, span, h) { return (h / w) * (Math.cosh(w * span / (2 * h)) - 1); }
  function sagCommon(span, w, h, sag) {
    var length = span + 8 * (sag * sag) / (3 * span);
    var ratio = sag / span;
    var extra = {
      sag_ft: pyRound(sag, 4),
      horizontal_tension_lb: pyRound(h, 2),
      conductor_length_ft: pyRound(length, 4),
      slack_ft: pyRound(length - span, 4),
      sag_to_span_ratio: pyRound(ratio, 5),
      support_tension_lb: pyRound(h + w * sag, 2)
    };
    var warnings = [];
    if (ratio > SAG_RATIO_WARN) {
      warnings.push("Sag is " + pyFixed(ratio * 100, 1) + "% of the span (above " + pyG(SAG_RATIO_WARN * 100) +
        "%): the parabolic approximation starts to drift from the exact catenary; compare catenary_sag_ft.");
      extra.catenary_sag_ft = pyRound(catenarySag(w, span, h), 4);
    }
    return { extra: extra, warnings: warnings };
  }
  function sagFromTension(spanFt, weight, tension) {
    var s = positive("span_ft", spanFt), w = positive("weight_lb_per_ft", weight), h = positive("tension_lb", tension);
    var sag = w * (s * s) / (8 * h);
    var c = sagCommon(s, w, h, sag);
    var length = c.extra.conductor_length_ft;
    var formula = "D = w*S^2/(8*H) = " + fmt(w) + "*" + fmt(s) + "^2/(8*" + fmt(h) + ") = " + fmt(pyRound(sag, 4)) + " ft\n" +
      "L = S + 8*D^2/(3*S) = " + fmt(s) + " + 8*" + fmt(pyRound(sag, 4)) + "^2/(3*" + fmt(s) + ") = " + fmt(length) + " ft";
    return result("Mid-span sag (parabolic)", pyRound(sag, 4), "ft", formula, SAG_REFERENCE,
                  { span_ft: s, weight_lb_per_ft: w, tension_lb: h }, c.extra, c.warnings);
  }
  function tensionFromSag(spanFt, weight, sagFt) {
    var s = positive("span_ft", spanFt), w = positive("weight_lb_per_ft", weight), d = positive("sag_ft", sagFt);
    var h = w * (s * s) / (8 * d);
    var c = sagCommon(s, w, h, d);
    var length = c.extra.conductor_length_ft;
    var formula = "H = w*S^2/(8*D) = " + fmt(w) + "*" + fmt(s) + "^2/(8*" + fmt(d) + ") = " + fmt(pyRound(h, 2)) + " lb\n" +
      "L = S + 8*D^2/(3*S) = " + fmt(s) + " + 8*" + fmt(d) + "^2/(3*" + fmt(s) + ") = " + fmt(length) + " ft";
    return result("Horizontal conductor tension (parabolic)", pyRound(h, 2), "lb", formula, SAG_REFERENCE,
                  { span_ft: s, weight_lb_per_ft: w, sag_ft: d }, c.extra, c.warnings);
  }

  // ---- voltage_drop.py
  var BRANCH_OR_FEEDER_PCT = 3.0, COMBINED_PCT = 5.0;
  var VD_REFERENCE = (
    "Effective-impedance voltage-drop approximation, VD = k*I*(R cos(theta) + X sin(theta))*L/1000 " +
    "with R, X in ohm/1000 ft and k = 2 (single-phase) or sqrt(3) (three-phase); see NFPA 70 (NEC) Chapter 9 Table 9 " +
    "notes. 3% / 5% guidance: informational notes under NEC 210.19 and 215.2 (numbering varies " +
    "by edition; recommendations, not requirements). Check the NEC edition and " +
    "utility standards that apply to you."
  );
  function voltageDrop(current, lengthFt, rOhm, nominalV, phases, xOhm, powerFactor) {
    if (phases === undefined) { phases = 1; }
    if (xOhm === undefined) { xOhm = 0.0; }
    if (powerFactor === undefined) { powerFactor = 1.0; }
    var i = positive("current_a", current), length = positive("length_ft", lengthFt);
    var r = positive("r_ohm_per_kft", rOhm), v = positive("nominal_v", nominalV);
    var ph = phasesArg(phases), x = nonNegative("x_ohm_per_kft", xOhm);
    var pf = inRange("power_factor", powerFactor, 0.0, 1.0, false);
    var cosT = pf, sinT = Math.sqrt(Math.max(0.0, 1.0 - pf * pf));
    var zEff = r * cosT + x * sinT;
    var k = ph === 1 ? 2.0 : Math.sqrt(3);
    var vd = k * i * zEff * length / 1000.0;
    var pct = pyRound(vd / v * 100.0, 9);
    if (vd >= v) {
      throw FieldCalcError("computed drop (" + fmt(pyRound(vd, 2)) + " V) is not less than the nominal voltage (" + fmt(v) +
                           " V); check the inputs");
    }
    var kText = ph === 1 ? "2" : "sqrt(3)";
    var formula = "VD = " + kText + "*I*(R*cos(theta) + X*sin(theta))*L/1000\n" +
      "   = " + kText + "*" + fmt(i) + "*(" + fmt(r) + "*" + fmt(pyRound(cosT, 4)) + " + " + fmt(x) + "*" + fmt(pyRound(sinT, 4)) + ")" +
      "*" + fmt(length) + "/1000 = " + fmt(pyRound(vd, 3)) + " V\n" +
      "%VD = VD/V*100 = " + fmt(pyRound(vd, 3)) + "/" + fmt(v) + "*100 = " + fmt(pyRound(pct, 3)) + " %";
    var warnings = [];
    if (pct > COMBINED_PCT) {
      warnings.push("Voltage drop is " + pyFixed(pct, 2) + "%, above the " + pyG(COMBINED_PCT) + "% combined feeder + branch " +
                    "guidance in the NEC informational notes; consider a larger conductor or shorter run.");
    } else if (pct > BRANCH_OR_FEEDER_PCT) {
      warnings.push("Voltage drop is " + pyFixed(pct, 2) + "%, above the " + pyG(BRANCH_OR_FEEDER_PCT) + "% guidance for a single " +
                    "branch circuit or feeder in the NEC informational notes.");
    }
    return result("Voltage drop (" + (ph === 1 ? "single" : "three") + "-phase)", pyRound(vd, 3), "V", formula, VD_REFERENCE,
      { current_a: i, length_ft: length, r_ohm_per_kft: r, x_ohm_per_kft: x, power_factor: pf, nominal_v: v, phases: ph },
      { percent_drop: pyRound(pct, 3), voltage_at_load_v: pyRound(v - vd, 3), effective_z_ohm_per_kft: pyRound(zEff, 5),
        within_3_percent: pct <= BRANCH_OR_FEEDER_PCT, within_5_percent: pct <= COMBINED_PCT },
      warnings);
  }

  // ---- fault.py
  var TYPICAL_Z_RANGE = [1.0, 10.0];
  var FAULT_REFERENCE = (
    "Infinite-bus approximation: I_FL = kVA*1000/(sqrt(3)*V_LL) or kVA*1000/V; " +
    "I_sc = I_FL/(Z%/100). See IEEE Std 551 (Violet Book) and IEEE Std 141 " +
    "(Red Book) short-circuit chapters; the same quick method appears in " +
    "transformer manufacturers' application guides. Upper bound only; a real " +
    "short-circuit study includes source and conductor impedance."
  );
  var FAULT_ASSUMPTION = (
    "Assumes an infinite (zero-impedance) primary source and a bolted fault right at the secondary " +
    "terminals: this is an UPPER BOUND. Actual fault current is lower once source, conductor and " +
    "arc impedance are included."
  );
  function faultCurrent(kva, voltageV, impedancePct, phases) {
    if (phases === undefined) { phases = 3; }
    var s = positive("kva", kva), v = positive("voltage_v", voltageV), z = positive("impedance_pct", impedancePct);
    if (z > 100) { throw FieldCalcError("impedance_pct must be at most 100, got " + fmt(z)); }
    var ph = phasesArg(phases), iFl, flText;
    if (ph === 3) {
      iFl = s * 1000 / (Math.sqrt(3) * v);
      flText = "I_FL = kVA*1000/(sqrt(3)*V_LL) = " + fmt(s) + "*1000/(sqrt(3)*" + fmt(v) + ") = " + fmt(pyRound(iFl, 2)) + " A";
    } else {
      iFl = s * 1000 / v;
      flText = "I_FL = kVA*1000/V = " + fmt(s) + "*1000/" + fmt(v) + " = " + fmt(pyRound(iFl, 2)) + " A";
    }
    var iSc = iFl / (z / 100);
    var formula = flText + "\nI_sc = I_FL/(Z%/100) = " + fmt(pyRound(iFl, 2)) + "/(" + fmt(z) + "/100) = " + fmt(pyRound(iSc, 1)) + " A";
    var warnings = [FAULT_ASSUMPTION];
    var lo = TYPICAL_Z_RANGE[0], hi = TYPICAL_Z_RANGE[1];
    if (!(lo <= z && z <= hi)) {
      warnings.push(fmt(z) + "% impedance is outside the " + fmt(lo) + "-" + fmt(hi) + "% typical of distribution " +
                    "transformers; check the nameplate.");
    }
    if (ph === 1) {
      warnings.push("Single-phase result is the full-winding (e.g. 240 V) value; on a 120/240 V center-tapped " +
                    "unit a 120 V line-to-neutral fault can be higher.");
    }
    return result("Bolted fault current at secondary (" + (ph === 1 ? "single" : "three") + "-phase, infinite bus)",
      pyRound(iSc, 1), "A", formula, FAULT_REFERENCE, { kva: s, voltage_v: v, impedance_pct: z, phases: ph },
      { full_load_amps: pyRound(iFl, 2), fault_current_ka: pyRound(iSc / 1000, 3), multiple_of_full_load: pyRound(100 / z, 3) },
      warnings);
  }

  // ---- transformer.py
  var STANDARD_KVA_1PH = [5, 10, 15, 25, 37.5, 50, 75, 100, 167, 250, 333, 500];
  var STANDARD_KVA_3PH = [15, 30, 45, 75, 112.5, 150, 225, 300, 500, 750, 1000, 1500, 2000, 2500];
  var XFMR_REFERENCE = (
    "kVA = kW x demand factor / pf x (1 + growth); next standard size up from common " +
    "IEEE/ANSI C57.12-series distribution transformer ratings; full-load amps " +
    "I = kVA*1000/(sqrt(3)*V_LL) or kVA*1000/V. Utility size tables, IEEE C57.91 loading " +
    "guidance and the actual load profile govern real selections."
  );
  function standardSizes(phases) { return phasesArg(phases) === 1 ? STANDARD_KVA_1PH : STANDARD_KVA_3PH; }
  function nextStandardSize(requiredKva, phases) {
    var req = positive("required_kva", requiredKva);
    var sizes = standardSizes(phases);
    for (var i = 0; i < sizes.length; i++) { if (sizes[i] >= req - 1e-9) { return sizes[i]; } }
    throw FieldCalcError("required " + fmt(pyRound(req, 2)) + " kVA exceeds the largest standard " + phases + "-phase rating " +
                         "(" + fmt(sizes[sizes.length - 1]) + " kVA) in this table; consider multiple units or a larger class");
  }
  function fullLoadAmps(kva, voltageV, phases) {
    var s = positive("kva", kva), v = positive("voltage_v", voltageV);
    if (phasesArg(phases) === 3) { return s * 1000 / (Math.sqrt(3) * v); }
    return s * 1000 / v;
  }
  function sizeTransformer(loadKw, secondaryV, phases, powerFactor, demandFactor, growthPct, primaryV) {
    if (phases === undefined) { phases = 1; }
    if (powerFactor === undefined) { powerFactor = 0.9; }
    if (demandFactor === undefined) { demandFactor = 1.0; }
    if (growthPct === undefined) { growthPct = 0.0; }
    if (primaryV === undefined) { primaryV = null; }
    var kw = positive("load_kw", loadKw), v2 = positive("secondary_v", secondaryV), ph = phasesArg(phases);
    var pf = inRange("power_factor", powerFactor, 0.0, 1.0, false);
    var df = inRange("demand_factor", demandFactor, 0.0, 1.0, false);
    var growth = nonNegative("growth_pct", growthPct);
    var v1 = primaryV === null ? null : positive("primary_v", primaryV);
    var required = kw * df / pf * (1 + growth / 100);
    var selected = nextStandardSize(required, ph);
    var i2 = fullLoadAmps(selected, v2, ph);
    var ampsFormula = ph === 3
      ? "I_sec = kVA*1000/(sqrt(3)*V_LL) = " + fmt(selected) + "*1000/(sqrt(3)*" + fmt(v2) + ") = " + fmt(pyRound(i2, 2)) + " A"
      : "I_sec = kVA*1000/V = " + fmt(selected) + "*1000/" + fmt(v2) + " = " + fmt(pyRound(i2, 2)) + " A";
    var formula = "kVA_req = kW*DF/pf*(1 + growth/100) = " + fmt(kw) + "*" + fmt(df) + "/" + fmt(pf) + "*(1 + " + fmt(growth) + "/100) " +
      "= " + fmt(pyRound(required, 3)) + " kVA\n" +
      "next standard " + ph + "-phase size >= " + fmt(pyRound(required, 3)) + " kVA -> " + fmt(selected) + " kVA\n" + ampsFormula;
    var extra = {
      required_kva: pyRound(required, 3),
      selected_kva: selected,
      loading_pct: pyRound(required / selected * 100, 2),
      secondary_full_load_amps: pyRound(i2, 2)
    };
    if (v1 !== null) { extra.primary_full_load_amps = pyRound(fullLoadAmps(selected, v1, ph), 3); }
    var warnings = [];
    if (required / selected > 0.95) {
      warnings.push("Required load is " + pyFixed(required / selected * 100, 0) + "% of the selected rating; little headroom " +
                    "is left for load you have not counted.");
    }
    if (v1 !== null && v1 < v2) { warnings.push("primary_v is lower than secondary_v; check that the voltages are not swapped."); }
    return result("Transformer size (" + (ph === 1 ? "single" : "three") + "-phase)", selected, "kVA", formula, XFMR_REFERENCE,
      { load_kw: kw, power_factor: pf, demand_factor: df, growth_pct: growth, phases: ph, secondary_v: v2, primary_v: v1 },
      extra, warnings);
  }

  // ---- rigging.py
  var MIN_ANGLE_DEG = 30.0, WARN_ANGLE_DEG = 45.0, MAX_LEGS = 4;
  var SLING_REFERENCE = (
    "Sling angle (load angle) factor 1/sin(theta), theta measured from horizontal; tension per " +
    "leg = (W/n)/sin(theta) (statics of a symmetric bridle; see any rigging handbook or " +
    "ASME B30.9, Slings). OSHA 29 CFR 1910.184 and 1926.251 require slings to be used within " +
    "their marked rated capacity for the hitch and angle. Equal load sharing assumed; always " +
    "use the rated capacity on the sling tag for the actual hitch and angle."
  );
  function radians(deg) { return deg * (Math.PI / 180.0); }
  function slingTension(loadLb, angleDeg, legs, wllLb) {
    if (legs === undefined) { legs = 2; }
    if (wllLb === undefined) { wllLb = null; }
    var w = positive("load_lb", loadLb), theta = number("angle_deg", angleDeg);
    if (typeof legs !== "number" || !Number.isInteger(legs) || legs < 1 || legs > MAX_LEGS) {
      throw FieldCalcError("legs must be a whole number from 1 to " + MAX_LEGS + ", got " + pyRepr(legs));
    }
    if (theta > 90) {
      throw FieldCalcError("angle_deg is measured from horizontal and cannot exceed 90 degrees, got " + fmt(theta));
    }
    if (theta < MIN_ANGLE_DEG) {
      throw FieldCalcError("sling angle " + fmt(theta) + " degrees is below the " + fmt(MIN_ANGLE_DEG) + "-degree minimum from " +
                           "horizontal; re-rig with longer slings or a spreader bar");
    }
    if (legs === 1 && theta !== 90) { throw FieldCalcError("a single-leg (vertical) hitch must be at 90 degrees from horizontal"); }
    var wll = wllLb === null ? null : positive("wll_lb", wllLb);
    var sinT = Math.sin(radians(theta));
    var factor = 1 / sinT;
    var tension = w / legs * factor;
    var formula = "angle factor = 1/sin(theta) = 1/sin(" + fmt(theta) + " deg) = 1/" + fmt(pyRound(sinT, 4)) + " " +
      "= " + fmt(pyRound(factor, 4)) + "\n" +
      "T_leg = (W/n)/sin(theta) = (" + fmt(w) + "/" + legs + ")*" + fmt(pyRound(factor, 4)) + " = " + fmt(pyRound(tension, 1)) + " lb";
    var extra = {
      angle_factor: pyRound(factor, 4),
      load_per_leg_vertical_lb: pyRound(w / legs, 2),
      horizontal_force_per_leg_lb: pyRound(tension * Math.cos(radians(theta)), 1)
    };
    var warnings = [];
    if (theta < WARN_ANGLE_DEG) {
      warnings.push("Sling angle " + fmt(theta) + " degrees is below " + fmt(WARN_ANGLE_DEG) + " degrees: leg tension is " +
                    pyFixed(factor, 2) + "x the vertical share and rises quickly as the angle flattens.");
    }
    if (legs > 2) {
      warnings.push(legs + "-leg bridle: unequal leg lengths mean two legs may carry the whole load. " +
                    "Rigging practice usually rates multi-leg bridles as if only two legs share it; rerun with " +
                    "legs=2 for that figure.");
    }
    if (wll !== null) {
      var loadFactor = tension / wll;
      extra.wll_lb = wll;
      extra.load_factor = pyRound(loadFactor, 4);
      extra.percent_of_wll = pyRound(loadFactor * 100, 2);
      extra.within_rated_capacity = loadFactor <= 1.0;
      formula += "\nload factor = T_leg/WLL = " + fmt(pyRound(tension, 1)) + "/" + fmt(wll) + " = " + fmt(pyRound(loadFactor, 4));
      if (loadFactor > 1.0) {
        warnings.push("OVER CAPACITY: each leg sees " + pyFixed(loadFactor * 100, 0) + "% of its rated working load limit. " +
                      "Do not make this lift as rigged.");
      }
    }
    return result("Sling leg tension", pyRound(tension, 1), "lb", formula, SLING_REFERENCE,
                  { load_lb: w, angle_deg: theta, legs: legs, wll_lb: wll }, extra, warnings);
  }

  // ---- mad.py (OSHA 29 CFR 1910.269 Table R-6 = 1926.960 Table V-5, educational snapshot)
  var UNQUALIFIED_FT = 10.0;
  var SNAPSHOT_NOTE = "values checked against the eCFR text of 29 CFR 1910.269 and 1926.960 as of 2026-12-01";
  //   label, low kV (exclusive), high kV (inclusive), p-g m, p-g ft, p-p m, p-p ft  (null = avoid contact)
  var MAD_TABLE = [
    ["0.050 to 0.300 kV", 0.050, 0.300, null, null, null, null],
    ["0.301 to 0.750 kV", 0.300, 0.750, 0.33, 1.09, 0.33, 1.09],
    ["0.751 to 5.0 kV", 0.750, 5.0, 0.63, 2.07, 0.63, 2.07],
    ["5.1 to 15.0 kV", 5.0, 15.0, 0.65, 2.14, 0.68, 2.24],
    ["15.1 to 36.0 kV", 15.0, 36.0, 0.77, 2.53, 0.89, 2.92],
    ["36.1 to 46.0 kV", 36.0, 46.0, 0.84, 2.76, 0.98, 3.22],
    ["46.1 to 72.5 kV", 46.0, 72.5, 1.00, 3.29, 1.20, 3.94]
  ].map(function (r) {
    return { label: r[0], low_kv: r[1], high_kv: r[2], phase_to_ground_m: r[3], phase_to_ground_ft: r[4],
             phase_to_phase_m: r[5], phase_to_phase_ft: r[6] };
  });
  var MIN_KV = MAD_TABLE[0].low_kv, MAX_KV = MAD_TABLE[MAD_TABLE.length - 1].high_kv;
  var NEVER_FOR_FIELD_USE = (
    "NEVER USE THIS FOR LIVE FIELD DECISIONS. Educational snapshot only - verify against the " +
    "current OSHA 1910.269 / 1926 Subpart V tables, NESC Rule 431 and your utility's work rules " +
    "before any work near energized parts."
  );
  var TABLE_FOOTNOTES = (
    "Table R-6 footnotes: distances apply only at elevations of 900 m (3,000 ft) or less (above " +
    "that, multiply by the Table R-5 altitude correction factor); for single-phase systems in the " +
    "two lowest tiers (up to 0.750 kV), use voltage-to-ground."
  );
  var MAD_REFERENCE = (
    "29 CFR 1910.269(l)(3) and Table R-6, 'Alternative Minimum Approach Distances for Voltages " +
    "of 72.5 kV and Less' (permitted by footnote 1 to Table R-3; identical to 29 CFR 1926.960 " +
    "Table V-5), nominal phase-to-phase voltage, elevation <= 900 m (3,000 ft); " +
    SNAPSHOT_NOTE + ". Unqualified-person distance: " +
    "29 CFR 1910.333(c)(3)(i) (10 ft for <= 50 kV to ground). EDUCATIONAL SNAPSHOT - verify " +
    "against the current OSHA/NESC tables and your utility's standards; regulations may have " +
    "been amended since this snapshot."
  );
  function findTier(voltageKv) {
    var kv = positive("voltage_kv", voltageKv);
    if (kv < MIN_KV) {
      throw FieldCalcError(fmt(kv) + " kV is below the table's lowest tier (" + fmt(MIN_KV) + " kV = 50 V); " +
                           "this table does not cover it");
    }
    if (kv > MAX_KV) {
      throw FieldCalcError(fmt(kv) + " kV is above " + fmt(MAX_KV) + " kV; tiers above 72.5 kV depend on the transient " +
                           "overvoltage factor and are deliberately not included in this educational table");
    }
    for (var i = 0; i < MAD_TABLE.length; i++) {
      var t = MAD_TABLE[i];
      if ((t.low_kv < kv && kv <= t.high_kv) || (i === 0 && kv === t.low_kv)) { return t; }
    }
    throw new Error("unreachable: table tiers are contiguous");
  }
  function madShow(ft, m) { return ft === null ? "avoid contact" : fmt(ft) + " ft (" + fmt(m) + " m)"; }
  function minimumApproachDistance(voltageKv) {
    var tier = findTier(voltageKv);
    var kv = voltageKv;
    var vLg = kv / Math.sqrt(3);
    var p2p = tier.phase_to_phase_ft, p2g = tier.phase_to_ground_ft;
    var formula = "table lookup (not a formula): " + fmt(kv) + " kV phase-to-phase -> tier '" + tier.label + "'\n" +
      "qualified, phase-to-phase exposure: " + madShow(p2p, tier.phase_to_phase_m) + "\n" +
      "qualified, phase-to-ground exposure: " + madShow(p2g, tier.phase_to_ground_m) + "\n" +
      "unqualified persons: " + fmt(kv) + "/sqrt(3) = " + fmt(pyRound(vLg, 2)) + " kV to ground <= 50 kV " +
      "-> " + fmt(UNQUALIFIED_FT) + " ft";
    return result("Minimum approach distance (EDUCATIONAL SNAPSHOT)", p2p, "ft", formula, MAD_REFERENCE,
      { voltage_kv: kv },
      {
        display: p2p === null ? "avoid contact (qualified); 10 ft (unqualified)"
          : fmt(p2p) + " ft qualified phase-to-phase; " + fmt(UNQUALIFIED_FT) + " ft unqualified",
        tier: tier.label,
        qualified_phase_to_phase_ft: p2p,
        qualified_phase_to_phase_m: tier.phase_to_phase_m,
        qualified_phase_to_ground_ft: p2g,
        qualified_phase_to_ground_m: tier.phase_to_ground_m,
        qualified_rule: p2p === null ? "avoid contact" : "minimum approach distance",
        unqualified_ft: UNQUALIFIED_FT,
        voltage_to_ground_kv: pyRound(vLg, 3),
        snapshot: SNAPSHOT_NOTE
      },
      [NEVER_FOR_FIELD_USE, TABLE_FOOTNOTES]);
  }

  // ---- web.py: field parsing, friendly errors and the /api/fieldcalc/<tool> payload
  var MAX_NUMBER = 1e9;
  var TOOL_FUNCS = {
    "sag": function (v) {
      return v.mode === "tension" ? tensionFromSag(v.span, v.weight, v.sag) : sagFromTension(v.span, v.weight, v.tension);
    },
    "voltage-drop": function (v) {
      return voltageDrop(v.current, v.length, v.r, v.voltage, v.phases, v.x !== null ? v.x : 0.0, v.pf);
    },
    "fault-current": function (v) { return faultCurrent(v.kva, v.voltage, v.impedance, v.phases); },
    "transformer": function (v) {
      return sizeTransformer(v.load_kw, v.secondary_v, v.phases, v.pf, v.demand_factor,
                             v.growth_pct !== null ? v.growth_pct : 0.0, v.primary_v);
    },
    "sling": function (v) { return slingTension(v.load, v.angle, v.legs, v.wll); },
    "mad": function (v) { return minimumApproachDistance(v.kv); }
  };
  var PARAM_LABELS = [
    ["span_ft", "Span length"], ["weight_lb_per_ft", "Wire weight"], ["tension_lb", "Pulling tension"],
    ["sag_ft", "Measured sag"], ["current_a", "Load current"], ["length_ft", "Length of run"],
    ["r_ohm_per_kft", "Wire resistance"], ["x_ohm_per_kft", "Wire reactance"], ["nominal_v", "System voltage"],
    ["power_factor", "Power factor"], ["kva", "Transformer size"], ["voltage_v", "Voltage"],
    ["impedance_pct", "Nameplate impedance"], ["load_kw", "Connected load"], ["secondary_v", "Secondary voltage"],
    ["primary_v", "Primary voltage"], ["demand_factor", "Demand factor"], ["growth_pct", "Room for growth"],
    ["required_kva", "Required size"], ["load_lb", "Total load weight"], ["angle_deg", "Sling angle"],
    ["legs", "Number of legs"], ["wll_lb", "Rated capacity"], ["voltage_kv", "Line voltage"], ["phases", "Service type"]
  ];
  var PARAM_LABELS_SORTED = PARAM_LABELS.slice().sort(function (a, b) { return b[0].length - a[0].length; });
  function friendlyCalcError(message) {
    var text = message;
    PARAM_LABELS_SORTED.forEach(function (pl) {
      text = text.replace(new RegExp("\\b" + pl[0] + "\\b", "g"), function () { return pl[1]; });
    });
    text = text.replace(/must be within \[([^,\]]+), ([^\]]+)\]/g, "must be between $1 and $2");
    text = text.replace(/must be within \(([^,\]]+), ([^\]]+)\]/g, "must be more than $1 and no more than $2");
    text = text.replace(/, got (.+)$/, " (you entered $1)");
    text = text.charAt(0).toUpperCase() + text.slice(1);
    return /\.$/.test(text) ? text : text + ".";
  }
  function fieldNumber(field, raw) {
    var label = field.label, value;
    if (raw === null || raw === undefined || (typeof raw === "string" && !raw.trim())) {
      if (field.required) { throw InputError("Please fill in \"" + label + "\"."); }
      return null;
    }
    if (typeof raw === "boolean") { throw InputError("\"" + label + "\" must be a number."); }
    if (typeof raw === "string") {
      value = pyFloat(raw.trim().replace(/,/g, ""));
      if (value === null) {
        throw InputError("\"" + label + "\" must be a number (you entered \"" + raw.trim().slice(0, 20) + "\").");
      }
    } else if (typeof raw === "number") {
      value = raw;
    } else {
      throw InputError("\"" + label + "\" must be a number.");
    }
    if (!isFinite(value)) { throw InputError("\"" + label + "\" must be a real number."); }
    if (value < 0) { throw InputError("\"" + label + "\" can't be negative."); }
    if (value > MAX_NUMBER) { throw InputError("\"" + label + "\" is too large."); }
    if (field.kind === "int") {
      if (value !== Math.trunc(value)) { throw InputError("\"" + label + "\" must be a whole number."); }
      return Math.trunc(value);
    }
    return value === 0 ? 0 : value;
  }
  function choiceKey(raw) {
    if (typeof raw === "string") { return raw.trim().toLowerCase(); }
    if (typeof raw === "number" && Number.isInteger(raw)) { return String(raw); }
    return null;
  }
  function parseToolParams(tool, params) {
    var spec = CONFIG.tools[tool], values = {};
    spec.fields.forEach(function (field) {
      if (field.kind !== "choice") { return; }
      var raw = has(params, field.name) ? params[field.name] : field["default"];
      var allowed = {};
      field.choices.forEach(function (c) { allowed[String(c[0])] = c[0]; });
      var key = choiceKey(raw);
      if (key === null || !Object.prototype.hasOwnProperty.call(allowed, key)) {
        throw InputError("\"" + field.label + "\" must be " + field.choices.map(function (c) { return c[1]; }).join(" or ") + ".");
      }
      values[field.name] = allowed[key];
    });
    spec.fields.forEach(function (field) {
      if (field.kind === "choice") { return; }
      var cond = field.show_if;
      if (cond && Object.keys(cond).some(function (k) { return values[k] !== cond[k]; })) {
        values[field.name] = null;
        return;
      }
      values[field.name] = fieldNumber(field, has(params, field.name) ? params[field.name] : null);
    });
    return values;
  }
  function has(obj, key) { return obj !== null && typeof obj === "object" && Object.prototype.hasOwnProperty.call(obj, key); }

  function fieldcalc(tool, params) {
    params = params || {};
    if (!Object.prototype.hasOwnProperty.call(CONFIG.tools, tool)) {
      throw InputError("There is no calculator called that. Choose one of: " + Object.keys(CONFIG.tools).join(", ") + ".");
    }
    var values = parseToolParams(tool, params);
    var r;
    try {
      r = TOOL_FUNCS[tool](values);
    } catch (exc) {
      if (exc && exc.fieldcalc) { throw InputError(friendlyCalcError(exc.message)); }
      throw exc;
    }
    var extra = {};
    Object.keys(r.extra).forEach(function (k) { if (k !== "display") { extra[k] = r.extra[k]; } });
    var inputs = {};
    Object.keys(r.inputs).forEach(function (k) { inputs[k] = r.inputs[k]; });
    return {
      tool: tool,
      title: CONFIG.tools[tool].title,
      name: r.name,
      answer: displayValue(r),
      value: r.value,
      units: r.units,
      formula: r.formula,
      warnings: r.warnings.slice(),
      reference: r.reference,
      extra: extra,
      inputs: inputs,
      disclaimer: DISCLAIMER,
      version: VERSION,
      engine: "browser"
    };
  }

  // ======================================================================
  // Storm simulation (port of stormsim.grid / storm / engine / dispatch / metrics / scenario)
  // ======================================================================
  var SUBSTATION = 0, BACKBONE = 1, LATERAL = 2, TRANSFORMER = 3;   // also NODE_LEVEL
  var TWO_PI = 2 * Math.PI;

  var GRID_DEFAULTS = {
    substations: 2, feeders_per_substation: 3, backbone_sections: [6, 10], section_length_km: 0.8,
    lateral_probability: 0.75, max_laterals_per_section: 2, transformers_per_lateral: [2, 6],
    transformer_spacing_km: 0.15, customers_per_transformer: [1, 12], hospitals: 1, water_pumps: 2,
    shelters: 2, area_km: 20.0
  };
  function gridConfig(overrides) {
    var c = {};
    Object.keys(GRID_DEFAULTS).forEach(function (k) { c[k] = GRID_DEFAULTS[k]; });
    Object.keys(overrides).forEach(function (k) { c[k] = overrides[k]; });
    return c;
  }
  var GRID_PRESETS = {
    small: gridConfig({ substations: 1, feeders_per_substation: 2, backbone_sections: [4, 6],
                        hospitals: 1, water_pumps: 1, shelters: 1, area_km: 10.0 }),
    medium: gridConfig({}),
    large: gridConfig({ substations: 4, feeders_per_substation: 4, backbone_sections: [8, 14],
                        hospitals: 2, water_pumps: 4, shelters: 3, area_km: 35.0 })
  };
  var FACILITY_KINDS = [["hospital", "Hospital", "hospitals", 3], ["water_pump", "Water Pump", "water_pumps", 2],
                        ["shelter", "Shelter", "shelters", 1]];

  function generateGrid(cfg, seed) {
    var rng = new PyRandom("stormsim-grid:" + seed);
    var ids = [], kind = [], xs = [], ys = [], parent = [], customers = [];
    var transformerIdx = [];
    function add(id, k, x, y, p, cust) {
      ids.push(id); kind.push(k); xs.push(x); ys.push(y); parent.push(p); customers.push(cust || 0);
      return ids.length - 1;
    }
    // _substation_sites
    var centre = cfg.area_km / 2, sites = [];
    if (cfg.substations === 1) {
      sites.push([centre, centre]);
    } else {
      var radius = cfg.area_km / 4;
      var offset = rng.uniform(0, 2 * Math.PI);
      for (var si = 0; si < cfg.substations; si++) {
        var angle = offset + 2 * Math.PI * si / cfg.substations;
        var sx = pyRound(centre + radius * Math.cos(angle) + rng.uniform(-0.5, 0.5), 3);
        var sy = pyRound(centre + radius * Math.sin(angle) + rng.uniform(-0.5, 0.5), 3);
        sites.push([sx, sy]);
      }
    }
    for (var s = 0; s < sites.length; s++) {
      var subId = "S" + (s + 1);
      var sub = add(subId, SUBSTATION, sites[s][0], sites[s][1], -1, 0);
      var heading0 = rng.uniform(0, 2 * Math.PI);
      for (var f = 1; f <= cfg.feeders_per_substation; f++) {
        var feederId = subId + "-F" + f;
        var heading = heading0 + 2 * Math.PI * (f - 1) / cfg.feeders_per_substation;
        var prev = sub;
        var nSections = rng.randint(cfg.backbone_sections[0], cfg.backbone_sections[1]);
        for (var b = 1; b <= nSections; b++) {
          heading += rng.uniform(-0.25, 0.25);
          var step = cfg.section_length_km * rng.uniform(0.8, 1.2);
          var section = add(feederId + "-B" + b, BACKBONE,
                            pyRound(xs[prev] + step * Math.cos(heading), 3),
                            pyRound(ys[prev] + step * Math.sin(heading), 3), prev, 0);
          prev = section;
          if (rng.random() >= cfg.lateral_probability) { continue; }
          var nLat = rng.randint(1, cfg.max_laterals_per_section);
          for (var l = 1; l <= nLat; l++) {
            var side = (l % 2) ? 1 : -1;
            var latHeading = heading + side * rng.uniform(Math.PI / 3, 2 * Math.PI / 3);
            var tapId = ids[section] + "-L" + l;
            var tap = add(tapId, LATERAL, pyRound(xs[section] + 0.1 * Math.cos(latHeading), 3),
                          pyRound(ys[section] + 0.1 * Math.sin(latHeading), 3), section, 0);
            var upstream = tap;
            var nT = rng.randint(cfg.transformers_per_lateral[0], cfg.transformers_per_lateral[1]);
            for (var t = 1; t <= nT; t++) {
              latHeading += rng.uniform(-0.3, 0.3);
              var spacing = cfg.transformer_spacing_km * rng.uniform(0.7, 1.3);
              var tx = pyRound(xs[upstream] + spacing * Math.cos(latHeading), 3);
              var ty = pyRound(ys[upstream] + spacing * Math.sin(latHeading), 3);
              var cust = rng.randint(cfg.customers_per_transformer[0], cfg.customers_per_transformer[1]);
              var xfmr = add(tapId + "-T" + t, TRANSFORMER, tx, ty, upstream, cust);
              transformerIdx.push(xfmr);
              upstream = xfmr;
            }
          }
        }
      }
    }
    var totalWanted = 0;
    FACILITY_KINDS.forEach(function (fk) { totalWanted += cfg[fk[2]]; });
    if (totalWanted > transformerIdx.length) { throw new Error("not enough transformers for the critical facilities"); }
    var picked = rng.sample(transformerIdx, totalWanted);
    var facilities = [];
    FACILITY_KINDS.forEach(function (fk) {
      for (var i = 1; i <= cfg[fk[2]]; i++) {
        facilities.push({ id: fk[0] + "-" + i, name: fk[1] + " " + i, kind: fk[0], node: picked.shift(), priority: fk[3] });
      }
    });
    return buildGrid(ids, kind, xs, ys, parent, customers, facilities);
  }

  function buildGrid(ids, kind, xs, ys, parent, customers, facilities) {
    var n = ids.length, i;
    var children = new Array(n), roots = [];
    for (i = 0; i < n; i++) { children[i] = []; }
    for (i = 0; i < n; i++) { if (parent[i] < 0) { roots.push(i); } else { children[parent[i]].push(i); } }
    var order = [], index = new Int32Array(n), size = new Int32Array(n);
    roots.forEach(function (r) {
      var stack = [r];
      while (stack.length) {
        var nid = stack.pop();
        order.push(nid);
        var ch = children[nid];
        for (var c = ch.length - 1; c >= 0; c--) { stack.push(ch[c]); }
      }
    });
    for (i = 0; i < n; i++) { index[order[i]] = i; }
    var custDown = new Float64Array(n), critAt = new Float64Array(n), critDown = new Float64Array(n);
    facilities.forEach(function (fac) { critAt[fac.node] += fac.priority; });
    for (i = n - 1; i >= 0; i--) {
      var nid = order[i], sz = 1, cd = customers[nid], kd = critAt[nid], ch = children[nid];
      for (var c = 0; c < ch.length; c++) { sz += size[ch[c]]; cd += custDown[ch[c]]; kd += critDown[ch[c]]; }
      size[nid] = sz; custDown[nid] = cd; critDown[nid] = kd;
    }
    var total = 0;
    for (i = 0; i < n; i++) { total += customers[i]; }
    return { n: n, ids: ids, kind: kind, x: xs, y: ys, parent: parent, customers: customers, children: children,
             roots: roots, order: order, index: index, size: size, custDown: custDown, critAt: critAt,
             critDown: critDown, facilities: facilities, totalCustomers: total };
  }

  function energizedNodes(grid, faultAtNode) {
    var en = new Uint8Array(grid.n), stack = [];
    for (var r = grid.roots.length - 1; r >= 0; r--) { if (faultAtNode[grid.roots[r]] < 0) { stack.push(grid.roots[r]); } }
    while (stack.length) {
      var nid = stack.pop();
      en[nid] = 1;
      var ch = grid.children[nid];
      for (var c = 0; c < ch.length; c++) { if (faultAtNode[ch[c]] < 0) { stack.push(ch[c]); } }
    }
    return en;
  }

  // ---- storm.py
  var SEVERITY_LEVELS = { light: 0.5, moderate: 1.0, severe: 2.0, extreme: 3.5 };
  var CREW_ASSESSMENT = 0, CREW_TREE = 1, CREW_LINE = 2;
  var BASE_DAMAGE = [0, 0.06, 0.09, 0.035];
  var FT_BACKBONE = "backbone_fault", FT_FUSE = "blown_fuse", FT_SPAN = "downed_span", FT_POLE = "broken_pole",
      FT_TREE = "tree_on_line";
  var STORM_PROFILES = {
    wind: {
      exposure: [0, 1.0, 1.0, 1.0],
      weights: [null,
        [[FT_BACKBONE, 3], [FT_POLE, 2], [FT_TREE, 3], [FT_SPAN, 2]],
        [[FT_FUSE, 5], [FT_TREE, 3], [FT_SPAN, 2], [FT_POLE, 1]],
        [[FT_SPAN, 4], [FT_TREE, 3], [FT_POLE, 2]]],
      lineWorkFactor: 1.0, travelSpeedFactor: 1.0
    },
    ice: {
      exposure: [0, 0.8, 1.2, 1.1],
      weights: [null,
        [[FT_BACKBONE, 2], [FT_POLE, 1], [FT_TREE, 3], [FT_SPAN, 4]],
        [[FT_FUSE, 4], [FT_TREE, 4], [FT_SPAN, 3], [FT_POLE, 1]],
        [[FT_SPAN, 5], [FT_TREE, 4], [FT_POLE, 1]]],
      lineWorkFactor: 1.25, travelSpeedFactor: 0.7
    }
  };
  var STEP_RANGES = {};
  STEP_RANGES[FT_BACKBONE] = [[CREW_ASSESSMENT, 0.5, 1.5], [CREW_LINE, 2.0, 5.0]];
  STEP_RANGES[FT_FUSE] = [[CREW_LINE, 0.5, 1.5]];
  STEP_RANGES[FT_SPAN] = [[CREW_LINE, 2.0, 4.0]];
  STEP_RANGES[FT_POLE] = [[CREW_ASSESSMENT, 0.5, 1.0], [CREW_LINE, 4.0, 8.0]];
  STEP_RANGES[FT_TREE] = [[CREW_TREE, 1.0, 3.0], [CREW_LINE, 1.0, 3.0]];
  // Pre-split each weight table into population / weights arrays.
  Object.keys(STORM_PROFILES).forEach(function (k) {
    var p = STORM_PROFILES[k];
    p.kinds = p.weights.map(function (w) { return w ? w.map(function (e) { return e[0]; }) : null; });
    p.wts = p.weights.map(function (w) { return w ? w.map(function (e) { return e[1]; }) : null; });
  });

  function quarterHours(hours) { return Math.max(0.25, pyRoundInt(hours * 4) / 4); }

  function generateDamage(grid, storm, seed) {
    var rng = new PyRandom("stormsim-storm:" + seed);
    var profile = STORM_PROFILES[storm.type], trackWidth = 6.0;
    var minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity, i;
    for (i = 0; i < grid.n; i++) {
      if (grid.x[i] < minX) { minX = grid.x[i]; }
      if (grid.x[i] > maxX) { maxX = grid.x[i]; }
      if (grid.y[i] < minY) { minY = grid.y[i]; }
      if (grid.y[i] > maxY) { maxY = grid.y[i]; }
    }
    var cx = (minX + maxX) / 2, cy = (minY + maxY) / 2;
    var spread = Math.max(maxX - minX, maxY - minY, 1.0);
    var tx = pyRound(cx + rng.uniform(-0.25, 0.25) * spread, 3);
    var ty = pyRound(cy + rng.uniform(-0.25, 0.25) * spread, 3);
    var th = pyRound(rng.uniform(0, Math.PI), 4);
    var sinH = Math.sin(th), cosH = Math.cos(th);
    var faults = [];
    for (var o = 0; o < grid.n; o++) {
      var nid = grid.order[o], k = grid.kind[nid];
      if (k === SUBSTATION) { continue; }
      var dist = Math.abs((grid.x[nid] - tx) * sinH - (grid.y[nid] - ty) * cosH);
      var ratio = dist / trackWidth;
      var intensity = 0.35 + 0.65 * Math.exp(-(ratio * ratio));
      var p = Math.min(BASE_DAMAGE[k] * profile.exposure[k] * storm.severity * intensity, 0.95);
      if (rng.random() >= p) { continue; }
      var ftype = rng.choicesWeighted(profile.kinds[k], profile.wts[k]);
      var fx, fy;
      if (ftype === FT_FUSE) {
        fx = grid.x[nid]; fy = grid.y[nid];
      } else {
        var par = grid.parent[nid];
        fx = pyRound((grid.x[nid] + grid.x[par]) / 2, 3);
        fy = pyRound((grid.y[nid] + grid.y[par]) / 2, 3);
      }
      var steps = STEP_RANGES[ftype].map(function (sr) {
        var hours = rng.uniform(sr[1], sr[2]);
        if (sr[0] === CREW_LINE) { hours *= profile.lineWorkFactor; }
        return { crew: sr[0], hours: quarterHours(hours) };
      });
      var num = faults.length + 1;
      var fid = "F" + (num < 10 ? "00" : num < 100 ? "0" : "") + num;
      faults.push({ idx: faults.length, id: fid, type: ftype, node: nid, x: fx, y: fy, steps: steps });
    }
    return faults;
  }

  // ---- dispatch.py strategies (rank arrays; smallest wins, ties broken on fault id)
  var STRATEGY_NAMES = ["nearest", "largest-outage", "critical-first", "backbone-first", "weighted"];
  var CRITICAL_WEIGHT = 100.0, FUTURE_WEIGHT = 0.25;
  /* Fill `out` with the strategy's rank tuple for (crew, fault); return its length. */
  function rankInto(name, st, crew, f, out) {
    var travel = st.travelHours(crew, f), g = st.grid;
    if (name === "nearest") { out[0] = travel; return 1; }
    st.restorable(f);
    var rc = st.rcCust[f.idx];
    switch (name) {
      case "largest-outage":
        out[0] = -rc; out[1] = -g.custDown[f.node]; out[2] = travel; return 3;
      case "critical-first":
        out[0] = -st.rcCrit[f.idx]; out[1] = -g.critDown[f.node]; out[2] = -rc; out[3] = travel; return 4;
      case "backbone-first":
        out[0] = g.kind[f.node]; out[1] = -rc; out[2] = -g.custDown[f.node]; out[3] = travel; return 4;
      default: { // weighted
        var laterC = g.custDown[f.node], nowK = st.rcCrit[f.idx], laterK = g.critDown[f.node];
        var value = (rc + FUTURE_WEIGHT * (laterC - rc)) + CRITICAL_WEIGHT * (nowK + FUTURE_WEIGHT * (laterK - nowK));
        var hours = travel + st.remainingWork(f);
        out[0] = -(value / hours); out[1] = travel; return 2;
      }
    }
  }
  function lessRank(a, aId, b, bId, len) {
    if (len === undefined) { len = a.length; }
    for (var i = 0; i < len; i++) {
      if (a[i] < b[i]) { return true; }
      if (a[i] > b[i]) { return false; }
    }
    return aId < bId;
  }

  // ---- engine.py
  function State(grid, faults, travel) {
    this.grid = grid;
    this.faults = faults;
    this.travel = travel;
    this.faultAtNode = new Int32Array(grid.n).fill(-1);
    for (var i = 0; i < faults.length; i++) { this.faultAtNode[faults[i].node] = i; }
    this.nextStep = new Int32Array(faults.length);
    this.reserved = new Uint8Array(faults.length);
    this.repaired = new Uint8Array(faults.length);
    this.rcValid = new Uint8Array(faults.length);
    this.rcCust = new Float64Array(faults.length);
    this.rcCrit = new Float64Array(faults.length);
    this.energized = energizedNodes(grid, this.faultAtNode);
    this.stack = [];
  }
  State.prototype.travelHours = function (crew, f) {
    var km = Math.hypot(f.x - crew.x, f.y - crew.y) * this.travel.roadFactor;
    return km / (this.travel.speedKmh * this.travel.speedFactor);
  };
  State.prototype.remainingWork = function (f) {
    var s = 0;
    for (var i = this.nextStep[f.idx]; i < f.steps.length; i++) { s += f.steps[i].hours; }
    return s;
  };
  /* restorable_nodes(): customers and critical score that come back if this fault alone is fixed now. */
  State.prototype.restorable = function (f) {
    if (this.rcValid[f.idx]) { return; }
    var g = this.grid, fan = this.faultAtNode, cust = 0, crit = 0, blocked = false;
    if (this.repaired[f.idx]) {
      blocked = true;
    } else {
      for (var a = g.parent[f.node]; a >= 0; a = g.parent[a]) { if (fan[a] >= 0) { blocked = true; break; } }
    }
    if (!blocked) {
      var stack = this.stack;
      stack.length = 0;
      stack.push(f.node);
      while (stack.length) {
        var nid = stack.pop();
        cust += g.customers[nid];
        crit += g.critAt[nid];
        var ch = g.children[nid];
        for (var c = 0; c < ch.length; c++) { if (fan[ch[c]] < 0) { stack.push(ch[c]); } }
      }
    }
    this.rcCust[f.idx] = cust;
    this.rcCrit[f.idx] = crit;
    this.rcValid[f.idx] = 1;
  };
  State.prototype.applyRepair = function (fi, t, restoreTime) {
    var f = this.faults[fi], g = this.grid;
    this.repaired[fi] = 1;
    this.faultAtNode[f.node] = -1;
    // A repair at node v only changes restorable_nodes() of faults above v (their walk no
    // longer stops at v) or below v (their upstream path may now be clear); keep the rest cached.
    var vs = g.index[f.node], ve = vs + g.size[f.node];
    for (var k = 0; k < this.faults.length; k++) {
      if (!this.rcValid[k]) { continue; }
      var u = this.faults[k].node, us = g.index[u], ue = us + g.size[u];
      if ((us <= vs && vs < ue) || (vs <= us && us < ve)) { this.rcValid[k] = 0; }
    }
    // Same result as recomputing energized_nodes() and diffing inside the subtree: in a radial
    // grid the only nodes that can come back are those reached from the repaired node through
    // unfaulted spans, and only if its parent is already energized.
    var par = g.parent[f.node];
    if (par >= 0 && !this.energized[par]) { return; }
    var en = this.energized, fan = this.faultAtNode, stack = this.stack;
    stack.length = 0;
    stack.push(f.node);
    while (stack.length) {
      var nid = stack.pop();
      if (!en[nid]) { en[nid] = 1; restoreTime[nid] = t; }
      var ch = g.children[nid];
      for (var c = 0; c < ch.length; c++) { if (fan[ch[c]] < 0) { stack.push(ch[c]); } }
    }
  };

  /* Binary min-heap of [finish, seq, crewIndex, faultIndex]. */
  function heapLess(a, b) { return a[0] < b[0] || (a[0] === b[0] && a[1] < b[1]); }
  function heapPush(h, item) {
    h.push(item);
    var i = h.length - 1;
    while (i > 0) {
      var p = (i - 1) >> 1;
      if (!heapLess(h[i], h[p])) { break; }
      var tmp = h[i]; h[i] = h[p]; h[p] = tmp; i = p;
    }
  }
  function heapPop(h) {
    var top = h[0], last = h.pop();
    if (h.length) {
      h[0] = last;
      var i = 0, n = h.length;
      for (;;) {
        var l = 2 * i + 1, r = l + 1, m = i;
        if (l < n && heapLess(h[l], h[m])) { m = l; }
        if (r < n && heapLess(h[r], h[m])) { m = r; }
        if (m === i) { break; }
        var tmp = h[i]; h[i] = h[m]; h[m] = tmp; i = m;
      }
    }
    return top;
  }

  function simulate(grid, faults, strategyName, crewCfg, travel, horizonHours) {
    var st = new State(grid, faults, travel);
    var depotX = 0, depotY = 0;
    grid.roots.forEach(function (r) { depotX += grid.x[r]; depotY += grid.y[r]; });
    depotX /= grid.roots.length; depotY /= grid.roots.length;
    var crews = [];
    [[CREW_ASSESSMENT, crewCfg.assessment], [CREW_TREE, crewCfg.tree], [CREW_LINE, crewCfg.line]].forEach(function (ct) {
      for (var i = 1; i <= ct[1]; i++) {
        crews.push({ type: ct[0], x: depotX, y: depotY, busy: false, travel: 0, work: 0, jobs: 0 });
      }
    });
    var restoreTime = new Float64Array(grid.n).fill(NaN);
    var darkAtStart = [];
    for (var n = 0; n < grid.n; n++) { if (!st.energized[n]) { darkAtStart.push(n); } }
    var heap = [], seq = 0;
    var cand = new Float64Array(4), bestRank = new Float64Array(4);

    function dispatch(t) {
      for (var ci = 0; ci < crews.length; ci++) {
        var crew = crews[ci];
        if (crew.busy) { continue; }
        var best = null, len = 0;
        for (var fi = 0; fi < faults.length; fi++) {
          if (st.repaired[fi] || st.reserved[fi]) { continue; }
          var f = faults[fi];
          if (f.steps[st.nextStep[fi]].crew !== crew.type) { continue; }
          len = rankInto(strategyName, st, crew, f, cand);
          if (best === null || lessRank(cand, f.id, bestRank, best.id, len)) {
            best = f;
            var tmp = bestRank; bestRank = cand; cand = tmp;
          }
        }
        if (best === null) { continue; }
        var step = best.steps[st.nextStep[best.idx]];
        var travelH = st.travelHours(crew, best);
        var arrive = t + travelH;
        var finish = arrive + step.hours;
        crew.busy = true;
        crew.travel += travelH;
        crew.work += step.hours;
        crew.jobs += 1;
        crew.x = best.x; crew.y = best.y;
        st.reserved[best.idx] = 1;
        heapPush(heap, [finish, seq++, ci, best.idx]);
      }
    }

    dispatch(0.0);
    var makespan = 0.0;
    while (heap.length) {
      var t = heap[0][0];
      makespan = t;
      while (heap.length && heap[0][0] === t) {
        var ev = heapPop(heap);
        crews[ev[2]].busy = false;
        var fi = ev[3];
        st.reserved[fi] = 0;
        st.nextStep[fi] += 1;
        if (st.nextStep[fi] >= faults[fi].steps.length) { st.applyRepair(fi, t, restoreTime); }
      }
      dispatch(t);
    }

    // metrics.compute_metrics
    var horizon = Math.max(horizonHours, makespan);
    var chi = 0, interrupted = 0, unrestored = 0, back24 = 0, etr = 0.0;
    darkAtStart.forEach(function (nid) {
      var c = grid.customers[nid];
      if (c <= 0) { return; }
      var end = restoreTime[nid];
      var restored = end === end;
      chi += c * Math.max(0.0, restored ? end : horizon);
      interrupted += c;
      if (!restored) { unrestored += c; } else {
        if (end > etr) { etr = end; }
        if (end <= 24.0) { back24 += c; }
      }
    });
    var total = grid.totalCustomers;
    var critTimes = [];
    var dark = new Uint8Array(grid.n);
    darkAtStart.forEach(function (nid) { dark[nid] = 1; });
    grid.facilities.forEach(function (fac) {
      if (dark[fac.node]) { var rt = restoreTime[fac.node]; critTimes.push(rt === rt ? rt : null); }
    });
    var critAvg, critMax;
    if (!critTimes.length) { critAvg = 0.0; critMax = 0.0; }
    else if (critTimes.some(function (v) { return v === null; })) { critAvg = null; critMax = null; }
    else { critAvg = sum(critTimes) / critTimes.length; critMax = Math.max.apply(null, critTimes); }
    var busy = crews.map(function (c) { return c.travel + c.work; });
    return {
      strategy: strategyName,
      customers_interrupted: interrupted,
      customer_hours: chi,
      saidi_min: total ? chi * 60.0 / total : 0.0,
      saifi: total ? interrupted / total : 0.0,
      caidi_min: interrupted ? chi * 60.0 / interrupted : 0.0,
      etr_hours: unrestored ? null : etr,
      pct_restored_24h: interrupted === 0 ? 100.0 : 100.0 * back24 / interrupted,
      critical_avg_hours: critAvg,
      critical_max_hours: critMax,
      crew_utilization_pct: (!busy.length || makespan <= 0) ? 0.0 : 100.0 * sum(busy) / (busy.length * makespan)
    };
  }

  // ---- scenario.compare
  /* Grids depend only on (size, seed) and are never modified, so keep the few we build. */
  var GRID_CACHE = {};
  function cachedGrid(sizeKey, seed) {
    var key = sizeKey + ":" + seed;
    if (!GRID_CACHE[key]) { GRID_CACHE[key] = generateGrid(GRID_PRESETS[sizeKey], seed); }
    return GRID_CACHE[key];
  }
  /* Like the server's lru_cache on _run_compare: identical inputs give identical answers. */
  var RAW_CACHE = {}, RAW_CACHE_KEYS = [];
  function cachedCompareRaw(sizeKey, stormType, severityName, crewCfg, seeds) {
    var key = [sizeKey, stormType, severityName, crewCfg.line, crewCfg.tree, crewCfg.assessment, seeds.length].join("|");
    if (!RAW_CACHE[key]) {
      RAW_CACHE[key] = JSON.stringify(compareRaw(sizeKey, stormType, severityName, crewCfg, seeds));
      RAW_CACHE_KEYS.push(key);
      if (RAW_CACHE_KEYS.length > 64) { delete RAW_CACHE[RAW_CACHE_KEYS.shift()]; }
    }
    return JSON.parse(RAW_CACHE[key]);
  }
  var AVERAGED = ["saidi_min", "saifi", "caidi_min", "customer_hours", "etr_hours", "pct_restored_24h",
                  "critical_avg_hours", "critical_max_hours", "crew_utilization_pct"];

  function compareRaw(sizeKey, stormType, severityName, crewCfg, seeds) {
    var storm = { type: stormType, severity: SEVERITY_LEVELS[severityName] };
    var profile = STORM_PROFILES[stormType];
    var travel = { speedKmh: 40.0, roadFactor: 1.4, speedFactor: profile.travelSpeedFactor };
    var results = {};
    STRATEGY_NAMES.forEach(function (nm) { results[nm] = []; });
    var faultsPer = [], customersPer = [], interruptedPer = [];
    seeds.forEach(function (seed) {
      var grid = cachedGrid(sizeKey, seed);
      var faults = generateDamage(grid, storm, seed);
      faultsPer.push(faults.length);
      customersPer.push(grid.totalCustomers);
      STRATEGY_NAMES.forEach(function (nm) { results[nm].push(simulate(grid, faults, nm, crewCfg, travel, 336.0)); });
      interruptedPer.push(results[STRATEGY_NAMES[0]][results[STRATEGY_NAMES[0]].length - 1].customers_interrupted);
    });
    var wins = {};
    STRATEGY_NAMES.forEach(function (nm) { wins[nm] = 0; });
    for (var i = 0; i < seeds.length; i++) {
      var bestChi = Infinity;
      STRATEGY_NAMES.forEach(function (nm) { bestChi = Math.min(bestChi, results[nm][i].customer_hours); });
      STRATEGY_NAMES.forEach(function (nm) { if (results[nm][i].customer_hours - bestChi <= 1e-9) { wins[nm] += 1; } });
    }
    var summaries = STRATEGY_NAMES.map(function (nm) {
      var means = {};
      AVERAGED.forEach(function (attr) {
        var vals = results[nm].map(function (r) { return r[attr]; });
        means[attr] = (!vals.length || vals.some(function (v) { return v === null; })) ? null : sum(vals) / vals.length;
      });
      return { strategy: nm, runs: results[nm].length, wins: wins[nm], means: means };
    });
    summaries.sort(function (a, b) {
      if (a.means.customer_hours !== b.means.customer_hours) { return a.means.customer_hours - b.means.customer_hours; }
      return a.strategy < b.strategy ? -1 : a.strategy > b.strategy ? 1 : 0;
    });
    return {
      seeds: seeds.slice(),
      faults_per_seed: faultsPer,
      customers_per_seed: customersPer,
      customers_interrupted_per_seed: interruptedPer,
      strategies: summaries.map(function (s) {
        var mean = {};
        AVERAGED.forEach(function (k) { mean[k] = s.means[k] === null ? null : pyRound(s.means[k], 3); });
        return { strategy: s.strategy, runs: s.runs, wins: s.wins, mean: mean };
      })
    };
  }

  // ---- web.py: comparison parsing and the /api/compare payload
  var PLAN_NAMES = {
    "weighted": ["Balanced Priority (Weighted)", "Balances customers, critical sites and travel time."],
    "backbone-first": ["Main Lines First (Backbone)", "Fixes the main lines out of the substation before side streets."],
    "critical-first": ["Hospitals & Critical Sites First", "Hospitals, then water pumps, then shelters, then everyone else."],
    "largest-outage": ["Biggest Outages First", "Always fixes whatever turns the most customers back on."],
    "nearest": ["Closest Job First", "Always drives to the nearest job to cut travel time."]
  };
  var COMPARE_LABELS = {
    line_crews: "Number of line crews", tree_crews: "Number of tree crews",
    assessment_crews: "Number of troublemen / assessors", seeds: "Number of practice storms"
  };
  var MAX_SEEDS_LARGE = 3;
  var SIZE_LABELS = { small: "Small", medium: "Medium", large: "Large" };
  var SIMULATED_NOTE = (
    "The town, the storm and the damage are simulated (made up by the computer) for " +
    "planning practice. Results show how the plans compare with each other, not what " +
    "would happen on a real system."
  );

  function wholeNumber(label, value, lo, hi) {
    if (typeof value === "boolean") { throw InputError(label + " must be a whole number."); }
    if (typeof value === "string") {
      var text = value.trim();
      if (!text) { throw InputError(label + " is missing. Please enter a whole number."); }
      var parsed = pyFloat(text);
      if (parsed === null) { throw InputError(label + " must be a whole number (you entered \"" + text.slice(0, 20) + "\")."); }
      value = parsed;
    }
    if (typeof value !== "number") { throw InputError(label + " must be a whole number."); }
    if (!isFinite(value)) { throw InputError(label + " must be a real number."); }
    if (value < 0) { throw InputError(label + " can't be negative."); }
    if (value !== Math.trunc(value)) { throw InputError(label + " must be a whole number, not a fraction."); }
    if (value < lo || value > hi) { throw InputError(label + " must be between " + lo + " and " + hi + "."); }
    return value;
  }
  function choice(label, value, choices) {
    var text = choiceKey(value);
    if (text === null || choices.indexOf(text) < 0) { throw InputError(label + " must be one of: " + choices.join(", ") + "."); }
    return text;
  }
  function blank(v) { return v === null || v === undefined || v === ""; }

  function parseCompareParams(params) {
    params = params || {};
    var preset = choice("Storm", has(params, "preset") ? params.preset : CONFIG.default_preset, Object.keys(CONFIG.presets));
    var storm = CONFIG.presets[preset].storm, severity = CONFIG.presets[preset].severity;
    if (!blank(params.storm)) { storm = choice("Storm type", params.storm, ["wind", "ice"]); }
    if (!blank(params.severity)) { severity = choice("Storm strength", params.severity, Object.keys(SEVERITY_LEVELS)); }
    var size = choice("Service area size", has(params, "size") ? params.size : "medium", Object.keys(SIZE_LABELS));
    var out = { preset: preset, storm: storm, severity: severity, size: size };
    Object.keys(CONFIG.limits).forEach(function (name) {
      var lim = CONFIG.limits[name];
      var raw = has(params, name) ? params[name] : lim["default"];
      out[name] = wholeNumber(COMPARE_LABELS[name], raw, lim.min, lim.max);
    });
    out.seeds_requested = out.seeds;
    if (size === "large") { out.seeds = Math.min(out.seeds, MAX_SEEDS_LARGE); }
    return out;
  }

  function hoursText(hours) {
    if (hours === null || hours === undefined) { return "Not within 14 days"; }
    if (hours < 1) {
      var minutes = pyRoundInt(hours * 60);
      return minutes === 0 ? "None" : minutes + " minute" + (minutes !== 1 ? "s" : "");
    }
    if (hours < 48) { return pyFixed(hours, 1) + " hours"; }
    return pyFixed(hours / 24, 1) + " days (" + pyGrouped(hours, 0) + " hours)";
  }
  function sortKey(v) { return v === null || v === undefined ? Infinity : v; }
  function minBy(arr, keyFn) {
    var best = arr[0], bestKey = keyFn(arr[0]);
    for (var i = 1; i < arr.length; i++) {
      var k = keyFn(arr[i]);
      if (lessRank(k, "", bestKey, "")) { best = arr[i]; bestKey = k; }
    }
    return best;
  }

  function compare(params) {
    var p = parseCompareParams(params);
    var seeds = [];
    for (var s = 1; s <= p.seeds; s++) { seeds.push(s); }
    var raw = cachedCompareRaw(p.size, p.storm, p.severity,
                         { line: p.line_crews, tree: p.tree_crews, assessment: p.assessment_crews }, seeds);
    var plans = raw.strategies.map(function (st) {
      var m = st.mean, names = PLAN_NAMES[st.strategy] || [st.strategy, ""];
      var saidiH = m.saidi_min / 60;
      return {
        key: st.strategy, name: names[0], description: names[1],
        saidi_minutes: m.saidi_min, saidi_hours: pyRound(saidiH, 3), saidi_text: hoursText(saidiH),
        saifi: m.saifi, caidi_minutes: m.caidi_min,
        critical_hours: m.critical_max_hours, critical_text: hoursText(m.critical_max_hours),
        critical_avg_hours: m.critical_avg_hours,
        all_restored_hours: m.etr_hours, all_restored_text: hoursText(m.etr_hours),
        customer_hours: m.customer_hours, customer_hours_text: pyGrouped(m.customer_hours, 0) + " customer-hours",
        pct_restored_24h: m.pct_restored_24h, storms_won: st.wins
      };
    });
    plans.sort(function (a, b) {
      if (a.saidi_minutes !== b.saidi_minutes) { return a.saidi_minutes - b.saidi_minutes; }
      return a.key < b.key ? -1 : a.key > b.key ? 1 : 0;
    });
    var overall = plans[0];
    var critical = minBy(plans, function (r) { return [sortKey(r.critical_hours), sortKey(r.critical_avg_hours), r.saidi_minutes]; });
    var cleanup = minBy(plans, function (r) { return [sortKey(r.all_restored_hours), r.saidi_minutes]; });
    var criticalTake, cleanupTake;
    if (plans.every(function (r) { return r.critical_hours === 0; })) {
      criticalTake = "No hospitals, water pumps or shelters lost power in this storm.";
    } else if (critical.critical_hours === null) {
      criticalTake = "No plan got every critical site back within 14 days. Try adding crews.";
    } else {
      criticalTake = "Every hospital, water pump and shelter back on in about " + critical.critical_text + ".";
    }
    if (cleanup.all_restored_hours === null) {
      cleanupTake = "No plan got everyone back on within 14 days. Try adding crews " +
                    "(tree crews are needed for trees on lines).";
    } else {
      cleanupTake = "Every customer back on in about " + cleanup.all_restored_text + ".";
    }
    function pick(plan, takeaway) { return { key: plan.key, name: plan.name, takeaway: takeaway }; }
    var n = raw.seeds.length;
    var presetCfg = CONFIG.presets[p.preset];
    var custom = p.storm !== presetCfg.storm || p.severity !== presetCfg.severity;
    return {
      version: VERSION,
      simulated: true,
      note: SIMULATED_NOTE,
      engine: "browser",
      inputs: {
        preset: p.preset, preset_label: custom ? "Custom storm" : presetCfg.label,
        storm: p.storm, severity: p.severity,
        size: p.size, size_label: SIZE_LABELS[p.size],
        line_crews: p.line_crews, tree_crews: p.tree_crews, assessment_crews: p.assessment_crews,
        seeds: n, seeds_requested: p.seeds_requested
      },
      town: {
        customers: pyRoundInt(sum(raw.customers_per_seed) / n),
        customers_out: pyRoundInt(sum(raw.customers_interrupted_per_seed) / n),
        damage_spots: pyRoundInt(sum(raw.faults_per_seed) / n),
        storms_averaged: n
      },
      best: {
        overall: pick(overall, "Lowest average wait: about " + overall.saidi_text + " per customer."),
        critical: pick(critical, criticalTake),
        cleanup: pick(cleanup, cleanupTake)
      },
      plans: plans
    };
  }

  var api = {
    VERSION: VERSION,
    CONFIG: CONFIG,
    DISCLAIMER: DISCLAIMER,
    SIMULATED_NOTE: SIMULATED_NOTE,
    STRATEGY_NAMES: STRATEGY_NAMES.slice(),
    fieldcalc: fieldcalc,
    compare: compare,
    // Lower-level pieces, exported for tests.
    _internal: {
      PyRandom: PyRandom, sha512: sha512, pyRound: pyRound, pyFixed: pyFixed, fmt: fmt, pyG: pyG,
      friendlyCalcError: friendlyCalcError, generateGrid: generateGrid, generateDamage: generateDamage,
      compareRaw: compareRaw, GRID_PRESETS: GRID_PRESETS
    }
  };
  root.StormSimEngine = api;
  if (typeof module !== "undefined" && module && module.exports) { module.exports = api; }
})(typeof window !== "undefined" ? window : (typeof globalThis !== "undefined" ? globalThis : this));
