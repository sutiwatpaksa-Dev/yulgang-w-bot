(function () {
  'use strict';

  var TOKEN = (document.querySelector('meta[name="yg-token"]') || {}).content || '';
  var POLL_MS = 2000;
  var PREVIEW_MS = 5000;
  var LOG_MS = 4000;
  var LOG_LINES = 20;

  var STATE_TH = {
    idle: 'ยังไม่เริ่ม',
    queued: 'รอคิว',
    booting: 'กำลังเปิด',
    running: 'กำลังทำงาน',
    hung: 'ค้าง-กำลังรีสตาร์ท',
    stopping: 'กำลังหยุด',
    backoff: 'รอเริ่มใหม่',
    stopped: 'หยุดแล้ว',
    needs_human: 'ต้องให้คนดู',
    failed: 'config ผิด'
  };
  var REASON_TH = {
    not_allowed: 'ไม่อนุญาตอินสแตนซ์นี้',
    main_not_confirmed: 'ต้องยืนยันว่าเป็นบัญชีหลัก',
    busy: 'ตอนนี้ทำไม่ได้ (กำลังทำงาน/รอคิว/เปลี่ยนโหมดได้เฉพาะตอนหยุด)',
    aborted: 'หยุดฉุกเฉินอยู่ กดล้างการหยุดฉุกเฉินก่อน',
    bad_mode: 'โหมดไม่ถูกต้อง',
    bad_tasks: 'งานย่อยไม่ถูกต้อง (เปลี่ยนได้เฉพาะตอนหยุด)',
    emulator_not_running: 'อีมูเลเตอร์ยังไม่เปิด (เปิด LDPlayer เองก่อน)',
    conflict_running: 'อินสแตนซ์ 0 กับ 1 เป็นบัญชีเดียวกัน ห้ามรันพร้อมกัน',
    foreign_bot: 'มีบอทอื่นรันอยู่นอกแผงนี้ (แผงไม่แตะ) ปิดมันก่อน',
    low_ram: 'RAM ว่างไม่พอที่จะเริ่ม',
    not_running: 'ไม่ได้ทำงานอยู่',
    bad_request: 'คำสั่งไม่ถูกต้อง',
    bad_config: 'config ของอินสแตนซ์นี้ผิด ดูเอกสาร docs/control.md'
  };
  var TASK_TH = {
    side_quests: 'เควสรอง (กดรับเครื่องหมายถูก)',
    exp_dungeon: 'ดันเจี้ยน EXP (แถวเควสสีเขียว)',
    level_farm: 'ฟาร์มเลเวล (เงื่อนไขเลื่อนขั้น: ฆ่ามอนสูงกว่า)',
    socket_gem: 'ฝังอัญมณี (ช่อง 1 ทุกชิ้นก่อน แล้วช่อง 2)',
    enhance: 'ตีบวกอุปกรณ์ (ทุกชิ้น +5 ก่อน แล้ว +10)',
    reputation: 'ชื่อเสียง',
    qi_upgrade: 'อัปเกรดปราณ (แข็งแกร่ง)',
    skills: 'วรยุทธ์ตามจุดแดง',
    bot_page: 'หน้าบอท (ไปเดี๋ยวนี้)',
    boss_challenge: 'รับท้าบอส'
  };
  var TASK_SHORT = {
    side_quests: 'เควสรอง', exp_dungeon: 'ดันเจี้ยน EXP', level_farm: 'ฟาร์มเลเวล',
    socket_gem: 'ฝังอัญมณี', enhance: 'ตีบวกอุปกรณ์', reputation: 'ชื่อเสียง',
    qi_upgrade: 'อัปเกรดปราณ', skills: 'วรยุทธ์', bot_page: 'หน้าบอท', boss_challenge: 'ท้าบอส'
  };
  // D58: skills / character upgrades depend on the class; the panel always names it
  var CLASS_TH = {sword: 'นักดาบ', ninja: 'นินจา', spear: 'นักทวน', saber: 'นักกระบี่',
                  healer: 'หมอ', archer: 'นักธนู'};
  var CLASS_TASKS = { skills: 1, qi_upgrade: 1 };
  var ABORT_TH = {
    low_ram: 'หยุดฉุกเฉิน: RAM ว่างต่ำเกินไป บอททุกตัวถูกสั่งหยุดแล้ว',
    disconnect_storm: 'หยุดฉุกเฉิน: หลุดการเชื่อมต่อพร้อมกันหลายเครื่อง',
    halt_rate: 'หยุดฉุกเฉิน: บอทหยุดรอคนดูบ่อยเกินไป'
  };
  var STARTABLE = { idle: 1, stopped: 1, needs_human: 1, failed: 1 };

  var cards = {};
  var lastState = null;
  var toastTimer = null;

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) { n.className = cls; }
    if (text !== undefined && text !== null) { n.textContent = text; }
    return n;
  }
  function $(id) { return document.getElementById(id); }
  function reasonText(r) { return REASON_TH[r] || ('ไม่สำเร็จ: ' + r); }

  function toast(msg) {
    var t = $('toast');
    t.textContent = msg;
    t.classList.remove('hidden');
    if (toastTimer) { clearTimeout(toastTimer); }
    toastTimer = setTimeout(function () { t.classList.add('hidden'); }, 5000);
  }

  function api(method, path, body) {
    var opt = { method: method, headers: {}, cache: 'no-store' };
    if (method === 'POST') {
      opt.headers['Content-Type'] = 'application/json';
      opt.headers['X-YG-Token'] = TOKEN;
      opt.body = JSON.stringify(body || {});
    }
    return fetch(path, opt);
  }

  function post(path, body) {
    return api('POST', path, body).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok || j.ok === false) {
          toast(reasonText(j.reason || ('HTTP ' + r.status)));
        }
        refresh();
      });
    }).catch(function () { toast('ติดต่อแผงไม่ได้'); });
  }

  // ---- cards ------------------------------------------------------------------------------------
  function fact(dl, name) {
    dl.appendChild(el('dt', null, name));
    var dd = el('dd', null, '—');
    dl.appendChild(dd);
    return dd;
  }

  function stat(box, name) {
    var s = el('div', 'stat');
    s.appendChild(el('span', 'stat-k', name));
    var v = el('span', 'stat-v', '—');
    s.appendChild(v);
    box.appendChild(s);
    return v;
  }

  function makeCard(row) {
    var i = row.index;
    var c = { index: i, userMode: null, timers: [] };
    c.root = el('article', 'card');

    var head = el('div', 'card-head');
    c.title = el('span', 'card-title', row.label + ' [' + i + ']');
    head.appendChild(c.title);
    if (row.is_main) {
      head.appendChild(el('span', 'badge-main', '⚠ บัญชีหลัก'));
    }
    c.pill = el('span', 'pill', '');
    head.appendChild(c.pill);
    c.root.appendChild(head);

    var stats = el('div', 'stats');
    c.fClass = stat(stats, 'อาชีพ');
    c.fLv = stat(stats, 'Lv');
    c.fExp = stat(stats, 'EXP/นาที');
    c.fGame = stat(stats, 'หน้าจอเกม');
    c.root.appendChild(stats);
    c.fNote = el('div', 'note hidden', '');
    c.root.appendChild(c.fNote);
    c.fClassWarn = el('div', 'note hidden', '');
    c.root.appendChild(c.fClassWarn);

    var more = el('details', 'more');
    c.moreSummary = el('summary', null, 'รายละเอียด');
    more.appendChild(c.moreSummary);
    var dl = el('dl', 'facts');
    c.fOnline = fact(dl, 'ออนไลน์');
    c.fEmu = fact(dl, 'อีมูเลเตอร์');
    c.fRestarts = fact(dl, 'รีสตาร์ท');
    c.fAlert = fact(dl, 'แจ้งเตือนล่าสุด');
    c.fRun = fact(dl, 'รันล่าสุด');
    more.appendChild(dl);
    c.root.appendChild(more);

    var ctl = el('div', 'controls');
    c.select = el('select');
    c.select.setAttribute('aria-label', 'โหมด');
    row.modes.forEach(function (m) {
      var o = el('option', null, m);
      o.value = m;
      c.select.appendChild(o);
    });
    c.select.addEventListener('change', function () {
      c.userMode = c.select.value;
      c.userTasks = false;  // a new mode brings that mode's default switches
      applyTaskDefaults(c);
    });
    ctl.appendChild(c.select);
    c.bStart = el('button', 'btn primary', '▶ เริ่ม');
    c.bStop = el('button', 'btn danger', '■ หยุด');
    c.bRestart = el('button', 'btn', '↻ เริ่มใหม่');
    [c.bStart, c.bStop, c.bRestart].forEach(function (b) { b.type = 'button'; ctl.appendChild(b); });
    c.root.appendChild(ctl);
    c.taskBoxes = {};
    c.taskInfo = {};
    c.userTasks = false;
    var det = el('details', 'tasks');
    c.taskSummary = el('summary', null, 'งานย่อย');
    det.appendChild(c.taskSummary);
    var quick = el('div', 'task-quick');
    [['เลือกทั้งหมด', true], ['ไม่เลือกเลย', false]].forEach(function (q) {
      var qb = el('button', 'link-btn', q[0]);
      qb.type = 'button';
      qb.addEventListener('click', function () {
        Object.keys(c.taskBoxes).forEach(function (n) { if (!c.taskBoxes[n].disabled) { c.taskBoxes[n].checked = q[1]; } });
        c.userTasks = true;
        updateTaskSummary(c);
      });
      quick.appendChild(qb);
    });
    det.appendChild(quick);
    var grid = el('div', 'task-grid');
    (row.task_names || []).forEach(function (name) {
      var lb = el('label', 'task');
      lb.title = TASK_TH[name] || name;
      var cb = el('input');
      cb.type = 'checkbox';
      cb.addEventListener('change', function () { c.userTasks = true; updateTaskSummary(c); });
      lb.appendChild(cb);
      lb.appendChild(document.createTextNode(' ' + (TASK_SHORT[name] || TASK_TH[name] || name) + ' '));
      var info = el('span', 'muted', '');
      lb.appendChild(info);
      grid.appendChild(lb);
      c.taskBoxes[name] = cb;
      c.taskInfo[name] = info;
    });
    det.appendChild(grid);
    c.root.appendChild(det);
    c.hint = el('div', 'hint', '');
    c.root.appendChild(c.hint);

    c.bStart.addEventListener('click', function () { onAction(c, 'start'); });
    c.bStop.addEventListener('click', function () { onAction(c, 'stop'); });
    c.bRestart.addEventListener('click', function () { onAction(c, 'restart'); });

    var media = el('div', 'media');
    var pr = el('div', 'preview-row');
    var lab = el('label');
    c.chk = el('input');
    c.chk.type = 'checkbox';
    lab.appendChild(c.chk);
    lab.appendChild(document.createTextNode(' แสดงภาพ'));
    pr.appendChild(lab);
    c.cap = el('a', null, 'ภาพล่าสุดที่บอทเก็บ');
    c.cap.href = '/api/capture/' + i + '/latest';
    c.cap.target = '_blank';
    c.cap.rel = 'noopener';
    pr.appendChild(c.cap);
    media.appendChild(pr);
    c.img = el('img', 'preview hidden');
    c.img.alt = 'ภาพตัวอย่างหน้าจอ';
    media.appendChild(c.img);
    c.root.appendChild(media);
    c.chk.addEventListener('change', function () { onPreviewToggle(c); });
    c.img.addEventListener('error', function () { c.img.classList.add('hidden'); });
    c.img.addEventListener('load', function () { c.img.classList.remove('hidden'); });

    c.log = el('pre', 'log', '');
    c.root.appendChild(c.log);
    c.timers.push(setInterval(function () { loadLog(c); }, LOG_MS));
    loadLog(c);
    return c;
  }

  function applyTaskDefaults(c) {
    var d = (c.row && c.row.task_defaults && c.row.task_defaults[c.select.value]) || {};
    Object.keys(c.taskBoxes).forEach(function (n) { c.taskBoxes[n].checked = !!d[n]; });
    updateTaskSummary(c);
  }

  function updateTaskSummary(c) {
    var names = Object.keys(c.taskBoxes);
    var on = names.filter(function (n) { return c.taskBoxes[n].checked; }).length;
    c.taskSummary.textContent = 'งานย่อย ' + on + '/' + names.length + ' เปิด';
  }

  function onAction(c, action) {
    var body = {};
    if (action !== 'stop') {
      if (c.select.value) { body.mode = c.select.value; }
      if (action === 'start' && c.userTasks) {
        body.tasks = {};
        Object.keys(c.taskBoxes).forEach(function (n) { body.tasks[n] = c.taskBoxes[n].checked; });
      }
      if (c.index === 0) {
        if (!window.confirm('นี่คือบัญชีหลัก (อินสแตนซ์ 0) ยืนยันเริ่มบอท?')) { return; }
        body.confirm_main = true;
      }
    }
    post('/api/instances/' + c.index + '/' + action, body);
  }

  function onPreviewToggle(c) {
    if (c.previewTimer) { clearInterval(c.previewTimer); c.previewTimer = null; }
    if (c.chk.checked) {
      var load = function () { c.img.src = '/api/preview/' + c.index + '.jpg?t=' + Date.now(); };
      load();
      c.previewTimer = setInterval(load, PREVIEW_MS);
    } else {
      c.img.classList.add('hidden');
      c.img.removeAttribute('src');
    }
  }

  function loadLog(c) {
    api('GET', '/api/log/' + c.index + '?n=' + LOG_LINES).then(function (r) {
      return r.ok ? r.json() : null;
    }).then(function (j) {
      if (!j || !Array.isArray(j.lines)) { return; }
      var atBottom = c.log.scrollTop + c.log.clientHeight >= c.log.scrollHeight - 8;
      c.log.textContent = j.lines.join('\n');
      if (atBottom) { c.log.scrollTop = c.log.scrollHeight; }
    }).catch(function () { /* the page keeps working when one poll fails */ });
  }

  // run-summary.json (docs/logging.md): state changes, captures, heartbeats of the last run
  function runSummaryText(s) {
    if (!s || typeof s !== 'object') { return '—'; }
    var parts = [];
    if (typeof s.state_changes === 'number') { parts.push(s.state_changes + ' เปลี่ยนสถานะ'); }
    if (typeof s.captures === 'number') { parts.push(s.captures + ' ภาพ'); }
    if (typeof s.heartbeats === 'number') { parts.push(s.heartbeats + ' heartbeat'); }
    return parts.length ? parts.join(' · ') : '—';
  }

  function yesNo(v) { return v === true ? 'ใช่' : (v === false ? 'ไม่' : '—'); }

  function updateCard(c, row) {
    c.root.classList.toggle('need-human', row.state === 'needs_human');
    c.root.classList.toggle('failed', row.state === 'failed');
    c.pill.textContent = STATE_TH[row.state] || row.state;
    c.pill.className = 'pill ' + row.state;
    c.fGame.textContent = row.game_state || '—';
    c.fOnline.textContent = yesNo(row.online);
    c.fExp.textContent = (row.exp_per_min === null || row.exp_per_min === undefined) ? '—' : String(row.exp_per_min);
    var cls = row.char_class ? (CLASS_TH[row.char_class] || row.char_class) : null;
    c.fClass.textContent = cls || 'ไม่ทราบ';
    c.fClass.title = cls ? 'อาชีพที่ระบุใน config' : 'ไม่ได้ระบุอาชีพ: ใช้ตัวที่เกมแนะนำ (ดูได้ในหน้า "ตัวละคร" ของเกม)';
    c.fClass.classList.toggle('unknown', !cls);
    c.fLv.textContent = (row.level === null || row.level === undefined) ? '—' : String(row.level);
    c.fRestarts.textContent = String(row.restarts);
    c.fEmu.textContent = row.emulator === true ? 'เปิด' : (row.emulator === false ? 'ปิด' : 'ไม่ทราบ');
    var alert = row.last_alert ? row.last_alert : '—';
    if (row.last_exit !== null && row.last_exit !== undefined && !(row.state in { running: 1, stopping: 1, hung: 1 })) {
      alert += ' (exit ' + row.last_exit + ')';
    }
    c.fAlert.textContent = alert;
    c.fRun.textContent = runSummaryText(row.summary);
    c.fNote.textContent = row.note ? reasonText(row.note) : '';
    c.fNote.classList.toggle('hidden', !row.note);
    c.moreSummary.textContent = 'รายละเอียด · อีมูเลเตอร์' + (row.emulator === true ? 'เปิด' : (row.emulator === false ? 'ปิด' : 'ไม่ทราบ'))
      + ' · รีสตาร์ท ' + row.restarts;
    c.root.classList.toggle('idle', !!STARTABLE[row.state] && row.state !== 'needs_human' && row.state !== 'failed');

    var classOn = Object.keys(CLASS_TASKS).filter(function (n) { return c.taskBoxes[n] && c.taskBoxes[n].checked; });
    c.fClassWarn.textContent = '⚠ งานที่ขึ้นกับอาชีพ (' + classOn.map(function (n) { return TASK_SHORT[n] || n; }).join(', ')
      + ') ยังไม่ได้ยืนยันกับทุกอาชีพ' + (cls ? '' : ' — อาชีพของเครื่องนี้ยังไม่ทราบ');
    c.fClassWarn.classList.toggle('hidden', classOn.length === 0);
    var editable = !!STARTABLE[row.state];
    c.row = row;
    Object.keys(c.taskBoxes).forEach(function (n) {
      c.taskBoxes[n].disabled = !editable;
      var u = (row.tasks_used || {})[n];
      c.taskInfo[n].textContent = u ? '— กดแล้ว ' + u.taps + ' ครั้ง' + (u.last ? ' (ล่าสุด ' + u.last.slice(11) + ')' : '') : '';
    });
    if (!c.userTasks) { applyTaskDefaults(c); }
    c.select.disabled = !editable;
    if (!editable || !c.userMode) { c.select.value = row.mode; c.userMode = editable ? c.userMode : null; }
    setButton(c.bStart, row.can.start);
    setButton(c.bStop, row.can.stop);
    setButton(c.bRestart, row.can.restart);
    c.hint.textContent = (editable && row.can.start) ? reasonText(row.can.start) : '';
  }

  function setButton(b, reason) {
    b.disabled = !!reason;
    b.title = reason ? reasonText(reason) : '';
  }

  // ---- page ---------------------------------------------------------------------------------------
  function renderBanners(st) {
    var box = $('banners');
    box.textContent = '';
    if (st.aborted) {
      var b = el('div', 'banner bad');
      b.appendChild(el('span', null, ABORT_TH[st.aborted] || 'หยุดฉุกเฉิน'));
      var btn = el('button', 'btn', 'ล้างการหยุดฉุกเฉิน');
      btn.type = 'button';
      btn.addEventListener('click', function () { post('/api/clear_abort', {}); });
      b.appendChild(btn);
      box.appendChild(b);
    }
    if (st.foreign) {
      box.appendChild(el('div', 'banner warn',
        st.fleet_cli ? 'พบฟลีต (bot.fleet run) รันอยู่ แผงนี้ไม่แตะ และจะไม่เริ่มบอทจนกว่าจะปิดมัน'
                     : 'พบบอทที่ไม่ได้ควบคุมโดยแผงนี้ แผงไม่แตะมัน และจะไม่เริ่มบอทจนกว่าจะปิดมัน'));
    }
    (st.warnings || []).forEach(function (w) {
      if (w === 'ram_unreadable') {
        box.appendChild(el('div', 'banner warn', 'อ่าน RAM ว่างไม่ได้ ระบบหยุดฉุกเฉินเมื่อ RAM ต่ำจึงไม่ทำงาน'));
      } else if (w === 'emulators_unreadable') {
        box.appendChild(el('div', 'banner warn', 'อ่านสถานะอีมูเลเตอร์ไม่ได้ (ldconsole)'));
      }
    });
  }

  function renderTop(st) {
    $('machine').textContent = st.machine_id || 'Yulgang';
    var ram = $('ram');
    ram.textContent = 'RAM ว่าง: ' + (st.free_ram_mb === null || st.free_ram_mb === undefined ? '—' : st.free_ram_mb + ' MB');
    ram.classList.toggle('low', typeof st.free_ram_mb === 'number' && st.free_ram_mb < (st.abort_ram_mb || 0) + 200);
    var parts = [];
    Object.keys(STATE_TH).forEach(function (k) {
      if (st.counts && st.counts[k]) { parts.push(STATE_TH[k] + ' ' + st.counts[k]); }
    });
    $('summary').textContent = parts.join(' · ');
    var need = (st.instances || []).some(function (r) { return r.state === 'needs_human'; });
    document.title = need ? '(!) Yulgang' : 'Yulgang';
  }

  function renderAlerts(list) {
    var ul = $('alerts');
    ul.textContent = '';
    $('alerts-empty').classList.toggle('hidden', list.length > 0);
    list.forEach(function (a) {
      var li = el('li');
      li.appendChild(el('span', 'at', a.at));
      li.appendChild(el('span', 'src', a.source));
      li.appendChild(el('span', null, a.kind + ': ' + a.text));
      if (a.detail) { li.title = a.detail; }
      ul.appendChild(li);
    });
  }

  function render(st) {
    lastState = st;
    renderTop(st);
    renderBanners(st);
    var box = $('cards');
    (st.instances || []).forEach(function (row) {
      if (!cards[row.index]) {
        cards[row.index] = makeCard(row);
        box.appendChild(cards[row.index].root);
      }
      updateCard(cards[row.index], row);
    });
    renderAlerts(st.alerts || []);
  }

  var offline = false;
  function refresh() {
    return api('GET', '/api/state').then(function (r) {
      if (!r.ok) { throw new Error('http'); }
      return r.json();
    }).then(function (st) {
      offline = false;
      render(st);
    }).catch(function () {
      if (!offline) { toast('ติดต่อแผงไม่ได้ (หน้าต่าง Yulgang Control ถูกปิดหรือยัง?)'); }
      offline = true;
    });
  }

  $('stop-all').addEventListener('click', function () {
    if (window.confirm('หยุดบอททุกตัวอย่างนุ่มนวล?')) { post('/api/stop_all', {}); }
  });

  refresh();
  setInterval(refresh, POLL_MS);
}());
