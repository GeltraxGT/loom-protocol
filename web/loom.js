'use strict';
/* Loom Protocol demo — in-browser simulation only.
   Model mirrors CONTRACT.md: W warp workers, draft rows cycle in order,
   a job (weft pick) progresses only on its row through raised, unbroken
   warp threads; broken threads do no work until rethreaded; tension
   faults add defect rework. Deterministic-ish: seeded PRNG. */
(function () {
  var W = 24;                 // warp threads
  var MAX_ROWS = 26;          // cloth rows kept on canvas
  var REPAIR_TICKS = 14;      // auto-rethread delay (ticks)
  var WEFT = ['#9a3b26', '#c97b2d', '#2f5d50', '#405a8a', '#7a3b5e'];
  var WARP = '#e8dcc0', WARP_DARK = '#c9b183';

  // Drafts: array of rows; each row is a function warpIndex -> raised?
  function draftRows(name) {
    var rows = [], r, i;
    if (name === 'plain') {
      for (r = 0; r < 2; r++) rows.push((function (r) { return function (i) { return (i + r) % 2 === 0; }; })(r));
    } else if (name === 'satin') {
      for (r = 0; r < 5; r++) rows.push((function (r) { return function (i) { return i % 5 === (r * 2) % 5; }; })(r));
    } else if (name === 'point') {
      var seq = [0, 1, 2, 3, 2, 1];
      seq.forEach(function (s) { rows.push(function (i) { return ((i - s) % 4 + 4) % 4 < 2; }); });
    } else { // twill 2/2
      for (r = 0; r < 4; r++) rows.push((function (r) { return function (i) { return ((i - r) % 4 + 4) % 4 < 2; }; })(r));
    }
    return rows;
  }

  // Seeded PRNG (mulberry32) so a reset replays the same faults.
  var seed = 20261213;
  function rand() {
    seed |= 0; seed = seed + 0x6D2B79F5 | 0;
    var t = Math.imul(seed ^ seed >>> 15, 1 | seed);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  }

  var els = {};
  ['loom', 'play', 'step', 'reset', 'breakBtn', 'repairBtn', 'tensionBtn',
   'pattern', 'speed', 'cPicks', 'cJobs', 'cDefects', 'cBroken', 'cRow',
   'status', 'draft', 'loading', 'app'].forEach(function (id) {
    els[id] = document.getElementById(id);
  });
  var ctx = els.loom.getContext('2d');
  var reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  var state;
  function reset() {
    seed = 20261213;
    state = {
      tick: 0, row: 0, picks: 0, jobs: 0, defects: 0,
      cloth: [],               // {row, colour, defect, brokenSnapshot[]}
      broken: {},              // warpIndex -> ticks until auto-rethread
      tension: {},             // warpIndex -> true while faulted
      tensionOn: false, shedPhase: 0, lastEvent: 'Loom warped and ready.'
    };
    els.tensionBtn.setAttribute('aria-pressed', 'false');
    renderDraft(); draw(); update();
  }

  function rows() { return draftRows(els.pattern.value); }
  function brokenCount() { return Object.keys(state.broken).length; }
  function shedSize(rowFn) {
    var n = 0;
    for (var i = 0; i < W; i++) if (rowFn(i) && !(i in state.broken)) n++;
    return n;
  }

  function step() {
    var draft = rows();
    var rowFn = draft[state.row % draft.length];
    var raised = shedSize(rowFn);
    // Tension faults: faulted raised threads cause defect rework.
    var faulted = Object.keys(state.tension).filter(function (i) {
      return rowFn(+i) && !(i in state.broken);
    }).length;
    var defect = faulted > 0;
    if (defect) state.defects += faulted;

    if (raised === 0) {
      state.lastEvent = 'Draft row ' + (state.row % draft.length + 1) +
        ': shed is empty — every raised warp thread is broken, so this pick cannot progress. Rethread to continue.';
    } else {
      state.cloth.push({
        row: state.row % draft.length, pattern: els.pattern.value,
        colour: WEFT[state.picks % WEFT.length], defect: defect,
        broken: Object.keys(state.broken).map(Number),
        tension: Object.keys(state.tension).map(Number)
      });
      if (state.cloth.length > MAX_ROWS) state.cloth.shift();
      state.picks++; state.jobs++;
      state.lastEvent = 'Pick ' + state.picks + ' woven on draft row ' +
        (state.row % draft.length + 1) + ' through a shed of ' + raised +
        ' raised warp threads.' + (defect
          ? ' Tension fault: ' + faulted + ' defect rework unit' + (faulted > 1 ? 's' : '') + ' added.'
          : '') + (brokenCount() ? ' ' + brokenCount() + ' broken thread(s) did no work.' : '');
    }
    // Auto-rethread countdown.
    Object.keys(state.broken).forEach(function (i) {
      if (--state.broken[i] <= 0) {
        delete state.broken[i];
        state.lastEvent += ' Warp thread ' + (+i + 1) + ' auto-rethreaded.';
      }
    });
    state.row++; state.tick++;
    draw(); update();
  }

  function breakThread() {
    var candidates = [];
    for (var i = 0; i < W; i++) if (!(i in state.broken)) candidates.push(i);
    if (!candidates.length) { state.lastEvent = 'Every warp thread is already broken.'; update(); return; }
    var pick = candidates[Math.floor(rand() * candidates.length)];
    state.broken[pick] = REPAIR_TICKS;
    state.lastEvent = 'Warp thread ' + (pick + 1) + ' broke. It does no work and leaves a gap ' +
      'until rethreaded (auto-rethread in ' + REPAIR_TICKS + ' picks, or press Rethread).';
    draw(); update();
  }

  function repair() {
    var n = brokenCount();
    state.broken = {};
    state.lastEvent = n ? 'Rethreaded ' + n + ' broken warp thread(s). Full shed restored.'
                        : 'No broken threads to rethread.';
    draw(); update();
  }

  function toggleTension() {
    state.tensionOn = !state.tensionOn;
    els.tensionBtn.setAttribute('aria-pressed', String(state.tensionOn));
    if (state.tensionOn) {
      state.tension = {};
      for (var k = 0; k < 3; k++) state.tension[Math.floor(rand() * W)] = true;
      state.lastEvent = 'Tension fault injected on warp thread(s) ' +
        Object.keys(state.tension).map(function (i) { return +i + 1; }).join(', ') +
        '. While raised, each adds defect rework.';
    } else {
      state.tension = {};
      state.lastEvent = 'Tension restored to the safe band. No new defects.';
    }
    draw(); update();
  }

  function update() {
    var draft = rows();
    els.cPicks.textContent = state.picks;
    els.cJobs.textContent = state.jobs;
    els.cDefects.textContent = state.defects;
    els.cBroken.textContent = brokenCount();
    els.cRow.textContent = 'Row ' + (state.row % draft.length + 1) + ' of ' +
      draft.length + ' · shed ' + shedSize(draft[state.row % draft.length]) + ' raised';
    els.status.textContent = state.lastEvent;
  }

  function renderDraft() {
    var draft = rows(), out = [];
    draft.forEach(function (fn, r) {
      var line = '';
      for (var i = 0; i < 16; i++) line += fn(i) ? '■' : '□';
      out.push((r === state.row % draft.length ? '→ ' : '  ') + line + '  row ' + (r + 1));
    });
    els.draft.textContent = out.join('\n');
  }

  function draw() {
    var cw = els.loom.width, ch = els.loom.height;
    var x0 = 70, x1 = cw - 70, top = 56, clothTop = 150, rowH = 14;
    var dx = (x1 - x0) / (W - 1);
    ctx.clearRect(0, 0, cw, ch);
    ctx.fillStyle = '#efe3cb'; ctx.fillRect(0, 0, cw, ch);
    // Loom frame
    ctx.fillStyle = '#6e5136';
    ctx.fillRect(x0 - 34, 28, 14, ch - 56); ctx.fillRect(x1 + 20, 28, 14, ch - 56);
    ctx.fillRect(x0 - 34, 28, x1 - x0 + 68, 14); ctx.fillRect(x0 - 34, ch - 42, x1 - x0 + 68, 14);
    ctx.fillStyle = '#241d16'; ctx.font = '15px Georgia, serif';
    ctx.fillText('warp beam — ' + W + ' warp threads (workers)', x0 - 20, 22);
    ctx.fillText('cloth — weft picks (jobs), newest at top', x0 - 20, ch - 12);

    var draft = rows();
    var curFn = draft[state.row % draft.length];

    // Cloth rows (newest first under the shed)
    state.cloth.slice().reverse().forEach(function (pick, ri) {
      var y = clothTop + 34 + ri * rowH;
      if (y > ch - 60) return;
      var fn = draftRows(pick.pattern)[pick.row];
      for (var i = 0; i < W; i++) {
        var x = x0 + i * dx;
        var isBroken = pick.broken.indexOf(i) >= 0;
        if (isBroken) { // visible gap, marked with an x in words-adjacent glyph
          ctx.strokeStyle = '#8a2b1d'; ctx.lineWidth = 1.6;
          ctx.beginPath(); ctx.moveTo(x - 4, y - 4); ctx.lineTo(x + 4, y + 4);
          ctx.moveTo(x + 4, y - 4); ctx.lineTo(x - 4, y + 4); ctx.stroke();
          continue;
        }
        var wobble = pick.tension.indexOf(i) >= 0 ? Math.sin(ri * 2 + i) * 3 : 0;
        if (fn(i)) { ctx.fillStyle = WARP_DARK; ctx.fillRect(x - dx / 2 + 1, y - rowH / 2 + 1, dx - 2, rowH - 2); }
        else { ctx.fillStyle = pick.colour; ctx.fillRect(x - dx / 2 + 1 + wobble, y - rowH / 2 + 1, dx - 2, rowH - 2); }
      }
      if (pick.defect) {
        ctx.fillStyle = '#8a2b1d'; ctx.font = '12px Georgia, serif';
        ctx.fillText('defect', 6, y + 4);
      }
    });

    // Warp threads + shed: raised threads lift toward viewer (drawn thicker, offset up)
    for (var i = 0; i < W; i++) {
      var x = x0 + i * dx, raised = curFn(i), broken = i in state.broken;
      var faulted = i in state.tension;
      ctx.strokeStyle = broken ? '#8a2b1d' : faulted ? '#c97b2d' : raised ? '#7a5c2e' : '#b39b6d';
      ctx.lineWidth = raised && !broken ? 4 : 2;
      ctx.setLineDash(broken ? [5, 6] : []);
      ctx.beginPath();
      var lift = raised && !broken ? 16 : 0;
      var wob = faulted ? 6 : 0;
      ctx.moveTo(x, top);
      ctx.quadraticCurveTo(x + wob, clothTop - lift, x, clothTop + 22);
      ctx.stroke(); ctx.setLineDash([]);
      if (broken) {
        ctx.fillStyle = '#8a2b1d'; ctx.font = 'bold 13px Georgia, serif';
        ctx.fillText('✕ broken', Math.min(x - 8, cw - 92), top + 30);
      }
    }
    // Shuttle / incoming pick through the shed
    ctx.strokeStyle = WEFT[state.picks % WEFT.length]; ctx.lineWidth = 5;
    ctx.beginPath(); ctx.moveTo(x0 - 16, clothTop + 8); ctx.lineTo(x1 + 16, clothTop + 8); ctx.stroke();
    ctx.fillStyle = '#241d16'; ctx.font = '14px Georgia, serif';
    ctx.fillText('shed open — draft row ' + (state.row % draft.length + 1) +
      ', ' + shedSize(curFn) + ' warp threads raised', x0 + 4, clothTop - 34);
    renderDraft();
  }

  // Playback
  var timer = null;
  function setPlaying(on) {
    if (on && !timer) {
      timer = setInterval(step, +els.speed.value);
      els.play.textContent = '❚❚ Pause'; els.play.setAttribute('aria-pressed', 'true');
    } else if (!on && timer) {
      clearInterval(timer); timer = null;
      els.play.textContent = '▶ Play'; els.play.setAttribute('aria-pressed', 'false');
    }
  }
  els.play.addEventListener('click', function () { setPlaying(!timer); });
  els.step.addEventListener('click', function () { setPlaying(false); step(); });
  els.reset.addEventListener('click', function () { setPlaying(false); reset(); });
  els.breakBtn.addEventListener('click', breakThread);
  els.repairBtn.addEventListener('click', repair);
  els.tensionBtn.addEventListener('click', toggleTension);
  els.pattern.addEventListener('change', function () {
    state.row = 0;
    state.lastEvent = 'Draft changed to ' + els.pattern.options[els.pattern.selectedIndex].text +
      '. The shed pattern changes from the next pick; woven cloth stays as history.';
    draw(); update();
  });
  els.speed.addEventListener('change', function () { if (timer) { setPlaying(false); setPlaying(true); } });
  document.addEventListener('keydown', function (e) {
    if (/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
    if (e.code === 'Space' && document.activeElement.tagName !== 'BUTTON') { e.preventDefault(); setPlaying(!timer); }
    else if (e.key === 's' || e.key === 'S') { setPlaying(false); step(); }
    else if (e.key === 'b' || e.key === 'B') breakThread();
    else if (e.key === 't' || e.key === 'T') toggleTension();
    else if (e.key === 'r' || e.key === 'R') repair();
  });

  reset();
  els.loading.hidden = true;
  els.app.hidden = false;
  if (reduced) {
    state.lastEvent = 'Reduced motion is on, so the loom starts paused. Step one pick at a time, or press Play if you want it to run.';
    update();
  }
  // Exposed for local verification only; not part of any API.
  window.__loomDemo = { step: step, breakThread: breakThread, toggleTension: toggleTension,
    repair: repair, getState: function () { return state; } };
})();
