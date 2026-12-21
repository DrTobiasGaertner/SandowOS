(function () {
  'use strict';

  const INTAKE_STORAGE_KEY = 'sandowos_intake_session_v1';
  const NUTRITION_TARGETS_STORAGE_KEY = 'sandowos_nutrition_targets_v1';

  const MEASUREMENT_KEYS = [
    'wrist_cm', 'height_cm', 'weight_kg', 'chest_cm', 'waist_cm', 'hips_cm',
    'neck_cm', 'bicep_left_cm', 'bicep_right_cm', 'forearm_cm', 'thigh_cm', 'calf_cm'
  ];

  const KG_TO_LB = 2.20462262;
  const REST_RING_CIRCUMFERENCE = 2 * Math.PI * 60; // r=60 => 376.99
  const CAL_RING_CIRCUMFERENCE = 2 * Math.PI * 42;  // r=42 => 263.89
  const MINI_RING_CIRCUMFERENCE = 2 * Math.PI * 16; // r=16 => 100.53

  const MUSCLE_LABELS = {
    chest: 'Chest',
    front_delts: 'Front Delts',
    side_delts: 'Side Delts',
    rear_delts: 'Rear Delts',
    traps: 'Traps',
    upper_back_lats: 'Upper Back / Lats',
    lower_back: 'Lower Back',
    biceps: 'Biceps',
    triceps: 'Triceps',
    forearms: 'Forearms',
    abs_core: 'Abs / Core',
    obliques: 'Obliques',
    glutes: 'Glutes',
    quads: 'Quads',
    hamstrings: 'Hamstrings',
    calves: 'Calves',
  };

  const MUSCLE_ALIAS_EXPANSION = {
    chest: ['chest'],
    front_delts: ['front_delts'],
    side_delts: ['side_delts'],
    rear_delts: ['rear_delts'],
    shoulders: ['front_delts', 'side_delts'],
    traps: ['traps'],
    neck: ['traps'],
    upper_back_lats: ['upper_back_lats'],
    upper_back: ['upper_back_lats'],
    lats: ['upper_back_lats'],
    lower_back: ['lower_back'],
    biceps: ['biceps'],
    triceps: ['triceps'],
    forearms: ['forearms'],
    abs_core: ['abs_core'],
    abs: ['abs_core'],
    core: ['abs_core'],
    obliques: ['obliques'],
    glutes: ['glutes'],
    quads: ['quads'],
    hamstrings: ['hamstrings'],
    calves: ['calves'],
  };

  const EXERCISE_CATALOG = [
    { name: 'Barbell Bench Press', primary: 'chest', secondary: ['front_delts', 'triceps'], rest: 150 },
    { name: 'Incline Dumbbell Press', primary: 'chest', secondary: ['front_delts', 'triceps'], rest: 120 },
    { name: 'Cable Crossover / Fly', primary: 'chest', secondary: ['front_delts'], rest: 75 },
    { name: 'Pec Deck Fly', primary: 'chest', secondary: ['front_delts'], rest: 75 },
    { name: 'Weighted Dips', primary: 'chest', secondary: ['triceps', 'front_delts'], rest: 120 },
    { name: 'Overhead Press (OHP)', primary: 'front_delts', secondary: ['side_delts', 'triceps', 'traps'], rest: 150 },
    { name: 'Seated Dumbbell Shoulder Press', primary: 'front_delts', secondary: ['side_delts', 'triceps'], rest: 120 },
    { name: 'Dumbbell Lateral Raise', primary: 'side_delts', secondary: ['traps'], rest: 60 },
    { name: 'Cable Lateral Raise', primary: 'side_delts', secondary: ['traps'], rest: 60 },
    { name: 'Reverse Pec Deck', primary: 'rear_delts', secondary: ['upper_back_lats', 'traps'], rest: 60 },
    { name: 'Face Pull', primary: 'rear_delts', secondary: ['traps', 'upper_back_lats'], rest: 60 },
    { name: 'Barbell Shrug', primary: 'traps', secondary: ['forearms'], rest: 90 },
    { name: 'Weighted Pull-Up', primary: 'upper_back_lats', secondary: ['biceps', 'rear_delts', 'forearms'], rest: 120 },
    { name: 'Lat Pulldown', primary: 'upper_back_lats', secondary: ['biceps', 'rear_delts'], rest: 90 },
    { name: 'Barbell Bent-Over Row', primary: 'upper_back_lats', secondary: ['rear_delts', 'biceps', 'lower_back'], rest: 120 },
    { name: 'Seated Cable Row', primary: 'upper_back_lats', secondary: ['rear_delts', 'biceps'], rest: 90 },
    { name: 'Chest-Supported Row', primary: 'upper_back_lats', secondary: ['rear_delts', 'biceps'], rest: 90 },
    { name: 'Conventional Deadlift', primary: 'lower_back', secondary: ['glutes', 'hamstrings', 'traps', 'forearms'], rest: 180 },
    { name: 'Back Extension', primary: 'lower_back', secondary: ['glutes', 'hamstrings'], rest: 75 },
    { name: 'Barbell Bicep Curl', primary: 'biceps', secondary: ['forearms'], rest: 75 },
    { name: 'Incline Dumbbell Curl', primary: 'biceps', secondary: ['forearms'], rest: 60 },
    { name: 'Hammer Curl', primary: 'biceps', secondary: ['forearms'], rest: 60 },
    { name: 'Preacher Curl', primary: 'biceps', secondary: ['forearms'], rest: 60 },
    { name: 'Triceps Rope Pushdown', primary: 'triceps', secondary: [], rest: 60 },
    { name: 'Overhead Cable Triceps Extension', primary: 'triceps', secondary: [], rest: 75 },
    { name: 'EZ-Bar Skullcrusher', primary: 'triceps', secondary: [], rest: 90 },
    { name: 'Wrist Curl / Reverse Curl', primary: 'forearms', secondary: ['biceps'], rest: 60 },
    { name: 'Hanging Leg Raise', primary: 'abs_core', secondary: ['obliques', 'forearms'], rest: 60 },
    { name: 'Cable Crunch', primary: 'abs_core', secondary: ['obliques'], rest: 60 },
    { name: 'Cable Woodchopper', primary: 'obliques', secondary: ['abs_core'], rest: 60 },
    { name: 'Hip Thrust', primary: 'glutes', secondary: ['hamstrings'], rest: 120 },
    { name: 'Back Squat', primary: 'quads', secondary: ['glutes', 'lower_back'], rest: 180 },
    { name: 'Bulgarian Split Squat', primary: 'quads', secondary: ['glutes', 'hamstrings'], rest: 90 },
    { name: 'Leg Press', primary: 'quads', secondary: ['glutes'], rest: 120 },
    { name: 'Leg Extension', primary: 'quads', secondary: [], rest: 75 },
    { name: 'Romanian Deadlift (RDL)', primary: 'hamstrings', secondary: ['glutes', 'lower_back'], rest: 120 },
    { name: 'Seated / Lying Leg Curl', primary: 'hamstrings', secondary: ['calves'], rest: 75 },
    { name: 'Standing Calf Raise', primary: 'calves', secondary: [], rest: 60 },
    { name: 'Seated Calf Raise', primary: 'calves', secondary: [], rest: 60 },
  ];

  const QUICK_REPLY_PRESETS = {
    goal: {
      label: 'Select Your Primary Goal',
      multi: false,
      options: [
        { label: 'Lose Weight', value: 'lose_weight', text: 'My goal is to lose weight while preserving strength.' },
        { label: 'Get Fit', value: 'get_fit', text: 'My goal is to get fit and build overall conditioning.' },
        { label: 'Get Athletic', value: 'get_athletic', text: 'My goal is to get athletic with balanced strength and power.' },
        { label: 'Gain Visual Muscle', value: 'gain_visual_muscle', text: 'My goal is to gain visual muscle toward Eugen Sandow proportions.' },
      ],
    },
    equipment: {
      label: 'Select Available Equipment',
      multi: false,
      options: [
        { label: 'No Equipment', value: 'none', text: 'I have no gym equipment (bodyweight only).' },
        { label: 'Home Gym', value: 'home_gym', text: 'I train in a home gym with barbells, dumbbells, and a bench/rack.' },
        { label: 'Full Gym', value: 'full_gym', text: 'I have access to a fully equipped commercial gym.' },
      ],
    },
    isolation_machines: {
      label: 'Select Preferred / Available Isolation Machines (Multi-Select)',
      multi: true,
      options: [
        { label: 'Cable Crossover', value: 'cable_crossover' },
        { label: 'Lat Pulldown', value: 'lat_pulldown' },
        { label: 'Seated Cable Row', value: 'seated_cable_row' },
        { label: 'Leg Curl', value: 'leg_curl' },
        { label: 'Leg Extension', value: 'leg_extension' },
        { label: 'Lateral Raise Machine', value: 'lateral_raise_machine' },
        { label: 'Pec Deck', value: 'pec_deck' },
        { label: 'Standing Calf Raise', value: 'standing_calf_raise' },
        { label: 'Preacher Curl', value: 'preacher_curl' },
        { label: 'Triceps Rope Pushdown', value: 'triceps_pushdown' },
        { label: 'None / Free Weights Only', value: 'none' },
      ],
    },
    compound_lifts: {
      label: 'Select Preferred / Available Powerlifting & Compound Lifts (Multi-Select)',
      multi: true,
      options: [
        { label: 'Back Squat', value: 'back_squat' },
        { label: 'Barbell Bench Press', value: 'bench_press' },
        { label: 'Conventional Deadlift', value: 'deadlift' },
        { label: 'Romanian Deadlift', value: 'romanian_deadlift' },
        { label: 'Overhead Press (OHP)', value: 'overhead_press' },
        { label: 'Weighted Pull-Up', value: 'pull_up' },
        { label: 'Barbell Row', value: 'barbell_row' },
        { label: 'Incline Bench Press', value: 'incline_bench_press' },
        { label: 'Dips', value: 'dips' },
        { label: 'Bulgarian Split Squat', value: 'bulgarian_split_squat' },
      ],
    },
  };

  const state = {
    activePage: 'intake',
    reminderDismissed: false,
    user: null,
    profile: null,
    intakeReminder: null,
    connectionStatus: { sheet_ok: false, adk_ok: false, adk_latency_ms: null },
    trainingPlan: [],
    liftLogs: [],
    rolling10dMuscles: null,
    nutritionLogs: [],
    bodyMeasurements: [],
    analyticsSnapshots: [],
    nutrition: {
      selectedDate: '',
      dateEntries: [],
      loadingDate: false,
      mealType: 'lunch',
      pendingPhoto: null, // { base64, mimeType, previewUrl, width, height, kb }
      estimating: false,
      saving: false,
      draft: null,
      editingEntryId: null,
      confirmDeleteId: null,
      expandedEntryIds: {},
      customTargets: null,
    },
    sessionId: 'session-' + new Date().toISOString().slice(0, 10),
    liftsUi: {
      activePlanDay: null,
      selectedExerciseName: '',
      weightUnit: 'kg', // 'kg' | 'lb'
      customTimeEnabled: false,
      lastPreviousEntry: null,
    },
    restTimer: {
      mode: 'countdown', // 'countdown' | 'stopwatch'
      running: false,
      targetSeconds: 90,
      remainingSeconds: 90,
      elapsedSeconds: 0,
      soundEnabled: true,
      intervalId: null,
    },
    charts: {
      strengthProgression: null,
      volumeConsistency: null,
      nutritionAdherence: null,
      bodyMeasurements: null,
    },
    analytics: {
      range: '30d', // '14d' | '30d' | '90d' | '1y' | 'all'
      loadedMaxDays: 30,
      loadingRange: false,
      selectedExercise: '',
      visibleMeasurementSeries: {
        weight_kg: true,
        waist_cm: true,
        chest_cm: true,
        bicep_cm: true,
        sandow_pct: true,
      },
      horizonView: 'all', // 'all' | 'short_term' | 'mid_term' | 'long_term'
      selectedSnapshotId: null,
      generating: false,
      justGeneratedId: null,
    },
    intake: {
      sessionId: null,
      messages: [],
      collectedState: {},
      missingFields: [
        'goal', 'height_cm', 'weight_kg', 'wrist_cm', 'chest_cm', 'waist_cm',
        'hours_per_week', 'days_per_week', 'equipment', 'isolation_machines', 'compound_lifts'
      ],
      isComplete: false,
      sending: false,
      multiSelectKind: null,
      multiSelectedValues: [],
      draftPlan: null,
      draftPlanId: null,
      draftQuarterLabel: null,
      draftSandowReport: null,
      latestSandowAssessment: null,
      pendingPhoto: null, // { base64, mimeType, previewUrl, kb, width, height }
    },
  };

  /* ----------------------- Utilities ----------------------- */
  function escapeHtml(str) {
    return String(str === null || str === undefined ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function safeJsonParse(raw, fallback) {
    if (!raw) return fallback;
    if (typeof raw === 'object') return raw;
    try {
      return JSON.parse(raw);
    } catch (_e) {
      return fallback;
    }
  }

  function extractCorrelationId(text) {
    const m = String(text || '').match(/(?:cid=|ref:\s*)([A-Za-z0-9._-]{6,64})/i);
    return m ? m[1] : '';
  }

  function stripCorrelationTag(text) {
    return String(text || '')
      .replace(/\s*\[cid=[A-Za-z0-9._-]{6,64}\]/gi, '')
      .replace(/,\s*cid=[A-Za-z0-9._-]{6,64}/gi, '')
      .trim();
  }

  function showToast(message, type, correlationId) {
    const container = document.getElementById('toastContainer');
    const toast = document.createElement('div');
    const isErr = type === 'error';
    const palette = isErr
      ? 'bg-red-950/95 border-red-700 text-red-100'
      : 'bg-zinc-900/95 border-sandow-gold/60 text-zinc-100';
    toast.className = 'px-4 py-3 rounded-xl border text-xs shadow-lg transition space-y-1 ' + palette;
    toast.setAttribute('role', isErr ? 'alert' : 'status');

    const cid = correlationId || extractCorrelationId(message);
    const cleanText = isErr ? stripCorrelationTag(message) : String(message || '');
    const msgDiv = document.createElement('div');
    msgDiv.textContent = cleanText;
    toast.appendChild(msgDiv);

    if (isErr && cid) {
      const refDiv = document.createElement('div');
      refDiv.className = 'font-mono text-[10px] text-red-300/80';
      refDiv.textContent = 'Ref ID: ' + cid;
      toast.appendChild(refDiv);
    }

    container.appendChild(toast);
    setTimeout(function () {
      toast.remove();
    }, isErr ? 6000 : 4500);
  }

  async function apiFetch(method, url, payload, actionName) {
    const fetchOpts = {
      method: method,
      credentials: 'same-origin',
      headers: {
        Accept: 'application/json',
      },
    };
    if (payload !== undefined && payload !== null && method !== 'GET') {
      fetchOpts.headers['Content-Type'] = 'application/json';
      fetchOpts.body = JSON.stringify(payload);
    }

    let resp;
    try {
      resp = await fetch(url, fetchOpts);
    } catch (networkErr) {
      const wrapped = new Error('Network error reaching SandowOS server. Please check your connection.');
      wrapped.correlationId = '';
      wrapped.friendlyMessage = wrapped.message;
      throw wrapped;
    }

    const headerCid = resp.headers.get('X-Correlation-ID') || '';
    let data = {};
    try {
      data = await resp.json();
    } catch (_parseErr) {
      data = {};
    }

    if (resp.status === 401) {
      const loginUrl = (data && data.login_url) || '/login';
      showToast('Your Google session expired. Redirecting to sign in...', 'error', headerCid);
      setTimeout(function () {
        window.location.href = loginUrl;
      }, 600);
      const authErr = new Error('Authentication required.');
      authErr.correlationId = (data && data.correlation_id) || headerCid;
      authErr.friendlyMessage = 'Authentication required.';
      throw authErr;
    }

    if (!resp.ok) {
      const cid = (data && data.correlation_id) || headerCid || extractCorrelationId(data && data.error);
      const friendlyMsg =
        stripCorrelationTag((data && (data.error || data.detail)) || ('HTTP ' + resp.status)) ||
        'Request failed. Please try again.';
      const wrapped = new Error(cid ? friendlyMsg + ' [cid=' + cid + ']' : friendlyMsg);
      wrapped.correlationId = cid;
      wrapped.friendlyMessage = friendlyMsg;
      try {
        console.error(
          JSON.stringify({
            severity: 'ERROR',
            component: 'flask_frontend_ui',
            action: 'api.' + (actionName || url),
            status_code: resp.status,
            correlation_id: cid || 'none',
            message: friendlyMsg,
          })
        );
      } catch (_logErr) {
        // Ignore console serialization failures
      }
      throw wrapped;
    }

    return data;
  }

  function rpc(fnName, arg) {
    switch (fnName) {
      case 'bootstrapApp':
        return apiFetch('GET', '/api/bootstrap', null, fnName);
      case 'checkConnectionStatus':
        return apiFetch('GET', '/api/connection-status', null, fnName);
      case 'intakeChatTurn':
        return apiFetch('POST', '/api/intake/chat', arg || {}, fnName);
      case 'analyzePhysiquePhoto':
        return apiFetch('POST', '/api/intake/sandow-assess', arg || {}, fnName);
      case 'approveAndSaveIntakePlan':
        return apiFetch('POST', '/api/plan/save', arg || {}, fnName);
      case 'logLiftSet':
        return apiFetch('POST', '/api/lifts/log', arg || {}, fnName);
      case 'getRollingMuscleVolume': {
        const days = Number(arg || 10);
        return apiFetch('GET', '/api/lifts/muscle-heatmap?days=' + encodeURIComponent(days), null, fnName);
      }
      case 'estimateMealMacros':
        return apiFetch('POST', '/api/nutrition/estimate', arg || {}, fnName);
      case 'saveNutritionEntry':
        return apiFetch('POST', '/api/nutrition/log', arg || {}, fnName);
      case 'getNutritionLogsByDate': {
        const params = new URLSearchParams();
        if (typeof arg === 'string') {
          params.set('date', arg);
        } else if (arg && typeof arg === 'object') {
          if (arg.date_iso) params.set('date', arg.date_iso);
          if (arg.start_iso) params.set('start_iso', arg.start_iso);
          if (arg.end_iso) params.set('end_iso', arg.end_iso);
        }
        return apiFetch('GET', '/api/nutrition/logs?' + params.toString(), null, fnName);
      }
      case 'updateNutritionEntry': {
        const entryId = (arg && arg.entry_id) || '';
        return apiFetch('PUT', '/api/nutrition/' + encodeURIComponent(entryId), arg || {}, fnName);
      }
      case 'deleteNutritionEntry': {
        const entryId = typeof arg === 'string' ? arg : (arg && arg.entry_id) || '';
        return apiFetch('DELETE', '/api/nutrition/' + encodeURIComponent(entryId), null, fnName);
      }
      case 'getAnalyticsDataset': {
        const rangeKey = String(arg || '30d');
        return apiFetch('GET', '/api/analytics/data?range=' + encodeURIComponent(rangeKey), null, fnName);
      }
      case 'generateAnalyticsAssessment':
      case 'generateAnalytics': {
        const payload = typeof arg === 'string' ? { horizon: arg } : (arg || {});
        return apiFetch('POST', '/api/analytics/assess', payload, fnName);
      }
      default:
        return Promise.reject(new Error('Unknown API operation: ' + fnName));
    }
  }

  /**
   * Resize & compress images client-side (max 1024px JPEG) to stay comfortably
   * inside Google Apps Script RPC & UrlFetchApp payload limits.
   */
  function resizeImageToBase64(file, maxDim, quality) {
    return new Promise(function (resolve, reject) {
      const reader = new FileReader();
      reader.onerror = function () { reject(new Error('Failed to read image file.')); };
      reader.onload = function (ev) {
        const img = new Image();
        img.onerror = function () { reject(new Error('Unsupported image format.')); };
        img.onload = function () {
          const limit = maxDim || 1024;
          let width = img.width;
          let height = img.height;
          if (width > limit || height > limit) {
            if (width > height) {
              height = Math.round((height * limit) / width);
              width = limit;
            } else {
              width = Math.round((width * limit) / height);
              height = limit;
            }
          }
          const canvas = document.createElement('canvas');
          canvas.width = width;
          canvas.height = height;
          const ctx = canvas.getContext('2d');
          ctx.fillStyle = '#ffffff';
          ctx.fillRect(0, 0, width, height);
          ctx.drawImage(img, 0, 0, width, height);
          const dataUrl = canvas.toDataURL('image/jpeg', quality || 0.8);
          const base64 = dataUrl.split(',')[1];
          const kb = Math.round((base64.length * 0.75) / 1024);
          resolve({
            base64: base64,
            mimeType: 'image/jpeg',
            previewUrl: dataUrl,
            width: width,
            height: height,
            kb: kb,
          });
        };
        img.src = ev.target.result;
      };
      reader.readAsDataURL(file);
    });
  }

  /* ----------------------- Theme Toggle ----------------------- */
  function applyTheme(theme) {
    const root = document.documentElement;
    const isDark = theme !== 'light';
    root.classList.toggle('dark', isDark);
    document.querySelectorAll('.theme-icon').forEach(function (el) {
      el.innerHTML = isDark ? '&#9790;' : '&#9728;';
    });
    try {
      localStorage.setItem('sandowos_theme', isDark ? 'dark' : 'light');
    } catch (_e) {
      // Ignore storage restrictions
    }
    if (state.activePage === 'analytics') {
      renderAnalyticsCharts();
    }
  }

  function initTheme() {
    let saved = 'dark';
    try {
      saved = localStorage.getItem('sandowos_theme') || 'dark';
    } catch (_e) {
      saved = 'dark';
    }
    applyTheme(saved);
  }

  /* ----------------------- Shell Renderers ----------------------- */
  function renderUserBadge() {
    if (!state.user) return;
    document.querySelectorAll('.user-display-name').forEach(function (el) {
      el.textContent = state.user.display_name || state.user.email;
    });
    document.querySelectorAll('.user-email-badge').forEach(function (el) {
      el.textContent = state.user.email || '';
    });
    document.querySelectorAll('.user-avatar-slot').forEach(function (el) {
      if (state.user.avatar_url) {
        el.innerHTML =
          '<img src="' +
          escapeHtml(state.user.avatar_url) +
          '" alt="Profile" class="w-full h-full object-cover" referrerpolicy="no-referrer" />';
      } else {
        el.textContent = state.user.initials || 'SO';
      }
    });

    const goalLabel = state.profile && state.profile.goal
      ? String(state.profile.goal).replace(/_/g, ' ')
      : 'ready';
    document.querySelectorAll('.user-goal-badge').forEach(function (el) {
      el.textContent = goalLabel;
    });
  }

  function renderConnectionStatus(statusObj) {
    const st = statusObj || state.connectionStatus || {};
    state.connectionStatus = st;
    let dotClass = 'bg-zinc-500';
    let label = 'Offline';

    const isLocal = st.storage_mode === 'local';
    if (st.sheet_ok && st.adk_ok) {
      dotClass = 'bg-emerald-400';
      label = isLocal ? 'Local Store & AI Connected' : 'Drive & AI Connected';
    } else if (st.sheet_ok && !st.adk_ok) {
      dotClass = 'bg-amber-400';
      label = isLocal ? 'Local Store Ready · AI Offline' : 'Sheet Ready · AI Offline';
    } else {
      dotClass = 'bg-red-500';
      label = 'Disconnected';
    }

    document.querySelectorAll('.conn-dot').forEach(function (dot) {
      dot.className = 'conn-dot w-2 h-2 rounded-full ' + dotClass;
    });
    document.querySelectorAll('.conn-label').forEach(function (el) {
      el.textContent = label;
    });
    document.querySelectorAll('.conn-latency').forEach(function (el) {
      el.textContent = st.adk_ok && st.adk_latency_ms ? st.adk_latency_ms + 'ms' : '';
    });
  }

  function getQuarterlyStatus_() {
    const todayIso = new Date().toISOString().slice(0, 10);
    const nextDue = String((state.profile && state.profile.next_intake_due) || '').slice(0, 10);
    const lastIntake = String((state.profile && state.profile.last_intake_date) || '').slice(0, 10);
    const isInitial = !lastIntake;
    const isDue = Boolean(nextDue && nextDue <= todayIso);
    return { todayIso: todayIso, nextDue: nextDue, lastIntake: lastIntake, isInitial: isInitial, isDue: isDue };
  }

  function renderQuarterlyReminder() {
    const banner = document.getElementById('quarterlyReminderBanner');
    const textEl = document.getElementById('quarterlyReminderText');
    const qs = getQuarterlyStatus_();

    // Update Intake page header status pill regardless of global banner dismissal
    const statusPill = document.getElementById('intakeStatusPill');
    const statusSub = document.getElementById('intakeStatusSubtext');
    if (statusPill) {
      if (qs.isInitial) {
        statusPill.textContent = 'Initial Quarterly Intake Needed';
        statusPill.className = 'text-[11px] font-semibold px-2.5 py-0.5 rounded-full bg-amber-500/20 text-amber-700 dark:text-sandow-gold border border-amber-500/40';
        if (statusSub) statusSub.textContent = 'Complete your first onboarding chat to calibrate Eugen Sandow ratios and generate your quarterly plan.';
      } else if (qs.isDue) {
        statusPill.textContent = 'Quarterly Reassessment Due (' + qs.nextDue + ')';
        statusPill.className = 'text-[11px] font-semibold px-2.5 py-0.5 rounded-full bg-red-500/15 text-red-500 border border-red-500/40';
        if (statusSub) statusSub.textContent = '90 days have elapsed since ' + qs.lastIntake + '. Run your quarterly check-in to refresh your training split.';
      } else {
        statusPill.textContent = 'Active Quarter · Next due ' + qs.nextDue;
        statusPill.className = 'text-[11px] font-semibold px-2.5 py-0.5 rounded-full bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/40';
        if (statusSub) statusSub.textContent = 'Last completed ' + qs.lastIntake + '. You can rerun your quarterly intake or upload a fresh Sandow photo anytime.';
      }
    }

    if (!banner || state.reminderDismissed) {
      if (banner) banner.classList.add('hidden');
      return;
    }

    if (qs.isDue) {
      textEl.textContent =
        'Quarterly Sandow check-in due (' +
        qs.nextDue +
        '). Update your measurements & refresh your quarterly TrainingPlan.';
      banner.classList.remove('hidden');
    } else if (qs.isInitial) {
      textEl.textContent =
        'Welcome to SandowOS! Complete your first quarterly intake to calibrate your Grecian Ideal plan.';
      banner.classList.remove('hidden');
    } else {
      banner.classList.add('hidden');
    }
  }

  function renderAuthRequiredCard(data) {
    const box = document.getElementById('globalLoading');
    const authBtn = data.authorization_url
      ? '<a href="' +
        escapeHtml(data.authorization_url) +
        '"  class="inline-flex items-center px-4 py-2 rounded-xl bg-sandow-gold text-zinc-950 font-bold text-xs">Authorize Google Drive &amp; Sheets</a>'
      : '';
    box.innerHTML =
      '<div class="sandow-card p-6 space-y-3 border-amber-500/40">' +
      '<h2 class="text-base font-bold">Google Drive Authorization Required</h2>' +
      '<p class="text-sm text-zinc-500 dark:text-zinc-300">' +
      escapeHtml(data.message || 'Please authorize SandowOS to create your personal fitness spreadsheet in Google Drive.') +
      '</p>' +
      '<div class="flex flex-wrap gap-2 pt-1">' +
      authBtn +
      '<button type="button" onclick="window.location.reload()" class="px-4 py-2 rounded-xl border border-zinc-300 dark:border-zinc-700 text-xs font-semibold">Reload App</button>' +
      '</div>' +
      '</div>';
  }

  /* ----------------------- Mannequin API & 10-Day Continuous Color Interpolation ----------------------- */
  function expandLegacyMuscleMap(rawMap) {
    const expanded = {};
    Object.keys(rawMap || {}).forEach(function (k) {
      const targets = MUSCLE_ALIAS_EXPANSION[String(k).toLowerCase()] || [String(k).toLowerCase()];
      targets.forEach(function (m) {
        if (expanded[m] !== 'priority') {
          expanded[m] = rawMap[k];
        }
      });
    });
    return expanded;
  }

  function lerpRgb(c1, c2, t) {
    const clamped = Math.max(0, Math.min(1, t));
    const r = Math.round(c1[0] + (c2[0] - c1[0]) * clamped);
    const g = Math.round(c1[1] + (c2[1] - c1[1]) * clamped);
    const b = Math.round(c1[2] + (c2[2] - c1[2]) * clamped);
    return '#' + [r, g, b].map(function (v) { return ('0' + v.toString(16)).slice(-2); }).join('');
  }

  /**
   * Continuous 10-day volume color scale:
   *   0 sets          -> White (#FFFFFF)
   *   1..5 sets (low) -> Soft Pink (#FBCFE8) -> Rose Pink (#F472B6)
   *   5..10+ sets     -> Rose Pink (#F472B6) -> Deep Red (#DC2626)
   */
  function interpolateMuscleColor(effectiveSets) {
    const sets = Math.max(0, Number(effectiveSets || 0));
    const WHITE = [255, 255, 255];      // #FFFFFF
    const SOFT_PINK = [251, 207, 232];  // #FBCFE8
    const ROSE_PINK = [244, 114, 182];  // #F472B6
    const DEEP_RED = [220, 38, 38];     // #DC2626

    if (sets <= 0) return '#FFFFFF';
    if (sets < 1) return lerpRgb(WHITE, SOFT_PINK, sets);
    if (sets <= 5) return lerpRgb(SOFT_PINK, ROSE_PINK, (sets - 1) / 4);
    if (sets < 10) return lerpRgb(ROSE_PINK, DEEP_RED, (sets - 5) / 5);
    return '#DC2626';
  }

  function formatRelativeDateLabel(isoStr) {
    if (!isoStr) return 'Not trained in last 10d';
    const dateOnly = String(isoStr).slice(0, 10);
    const ms = Date.parse(isoStr);
    if (isNaN(ms)) return 'Last: ' + dateOnly;
    const diffDays = Math.max(0, Math.floor((Date.now() - ms) / (24 * 60 * 60 * 1000)));
    const rel = diffDays === 0 ? 'today' : diffDays === 1 ? 'yesterday' : diffDays + 'd ago';
    return 'Last: ' + dateOnly + ' (' + rel + ')';
  }

  function computeLocalRolling10d_() {
    const cutoffMs = Date.now() - 10 * 24 * 60 * 60 * 1000;
    const muscles = {};
    Object.keys(MUSCLE_LABELS).forEach(function (m) {
      muscles[m] = { muscle: m, effective_sets: 0, direct_sets: 0, secondary_sets: 0, last_trained_iso: '' };
    });
    let totalSets = 0;
    (state.liftLogs || []).forEach(function (row) {
      const ms = Date.parse(row.timestamp_iso || '');
      if (!isNaN(ms) && ms < cutoffMs) return;
      totalSets += 1;
      const ts = String(row.timestamp_iso || '');
      const seenP = {};
      (MUSCLE_ALIAS_EXPANSION[String(row.muscle_group_primary || '').toLowerCase()] || []).forEach(function (m) {
        if (!muscles[m] || seenP[m]) return;
        seenP[m] = true;
        muscles[m].effective_sets += 1.0;
        muscles[m].direct_sets += 1;
        if (ts > muscles[m].last_trained_iso) muscles[m].last_trained_iso = ts;
      });
      const seenS = {};
      String(row.muscle_groups_secondary_csv || '').split(',').forEach(function (tok) {
        const clean = tok.trim().toLowerCase();
        (MUSCLE_ALIAS_EXPANSION[clean] || []).forEach(function (m) {
          if (!muscles[m] || seenP[m] || seenS[m]) return;
          seenS[m] = true;
          muscles[m].effective_sets += 0.5;
          muscles[m].secondary_sets += 1;
          if (ts > muscles[m].last_trained_iso) muscles[m].last_trained_iso = ts;
        });
      });
    });
    Object.keys(muscles).forEach(function (m) {
      muscles[m].effective_sets = Math.round(muscles[m].effective_sets * 10) / 10;
    });
    return { window_days: 10, total_sets: totalSets, muscles: muscles };
  }

  function updateMannequinTooltip(scope, muscleKey, rollingMuscles) {
    const root = document.querySelector('[data-mannequin-scope="' + scope + '"]');
    if (!root) return;
    const swatch = root.querySelector('.mannequin-tooltip-swatch');
    const titleEl = root.querySelector('.mannequin-tooltip-title');
    const detailEl = root.querySelector('.mannequin-tooltip-detail');
    if (!titleEl || !detailEl) return;

    const label = MUSCLE_LABELS[muscleKey] || muscleKey;
    const stats = (rollingMuscles && rollingMuscles[muscleKey]) || {
      effective_sets: 0, direct_sets: 0, secondary_sets: 0, last_trained_iso: ''
    };
    const color = interpolateMuscleColor(stats.effective_sets);

    if (swatch) swatch.style.backgroundColor = color;
    titleEl.textContent = label + ' — ' + stats.effective_sets + ' eff. sets';
    detailEl.textContent =
      stats.effective_sets > 0
        ? stats.direct_sets + ' direct · ' + stats.secondary_sets + ' sec · ' + formatRelativeDateLabel(stats.last_trained_iso)
        : '0 sets in last 10 days';
  }

  function applyMannequinStates(scope, muscleStateMap) {
    const root = document.querySelector('[data-mannequin-scope="' + scope + '"]');
    if (!root) return;
    const expanded = expandLegacyMuscleMap(muscleStateMap);
    const legend = root.querySelector('.mannequin-heatmap-legend');
    if (legend && scope === 'intake') {
      legend.classList.add('hidden');
    }
    root.querySelectorAll('.muscle-region').forEach(function (el) {
      el.classList.remove(
        'state-primary',
        'state-secondary',
        'state-priority',
        'state-optimal',
        'state-dominant'
      );
      const muscle = el.getAttribute('data-muscle');
      const nextState = expanded[muscle];
      if (nextState) {
        el.classList.add('state-' + nextState);
      }
    });
  }

  function renderRollingMannequin(scope, rollingData) {
    const root = document.querySelector('[data-mannequin-scope="' + scope + '"]');
    if (!root) return;
    const data = rollingData || state.rolling10dMuscles || computeLocalRolling10d_();
    const muscles = data.muscles || {};

    if (scope === 'lifts') {
      const badge = document.getElementById('rolling10dSetsBadge');
      if (badge) badge.textContent = (data.total_sets || 0) + ' sets / 10d';
    }

    root.querySelectorAll('.muscle-region').forEach(function (group) {
      group.classList.remove('state-primary', 'state-secondary', 'state-priority', 'state-optimal', 'state-dominant');
      const mKey = group.getAttribute('data-muscle');
      const stats = muscles[mKey] || { effective_sets: 0, direct_sets: 0, secondary_sets: 0, last_trained_iso: '' };
      const fillHex = interpolateMuscleColor(stats.effective_sets);
      const strokeHex = stats.effective_sets >= 8 ? '#991b1b' : stats.effective_sets >= 1 ? '#be185d' : '#94a3b8';

      group.querySelectorAll('path, rect, ellipse').forEach(function (shape) {
        shape.style.fill = fillHex;
        shape.style.stroke = strokeHex;
      });

      const titleTag = group.querySelector('title');
      if (titleTag) {
        titleTag.textContent =
          (MUSCLE_LABELS[mKey] || mKey) +
          ': ' + stats.effective_sets + ' effective sets (10d) · ' +
          formatRelativeDateLabel(stats.last_trained_iso);
      }
    });
  }

  function bindMannequinTooltips(scope) {
    const root = document.querySelector('[data-mannequin-scope="' + scope + '"]');
    if (!root) return;
    root.querySelectorAll('.muscle-region').forEach(function (group) {
      const mKey = group.getAttribute('data-muscle');
      const activate = function () {
        root.querySelectorAll('.muscle-region').forEach(function (g) {
          g.classList.toggle('is-active-hover', g.getAttribute('data-muscle') === mKey);
        });
        const data = state.rolling10dMuscles || computeLocalRolling10d_();
        updateMannequinTooltip(scope, mKey, data.muscles || {});
      };
      const clearHover = function () {
        root.querySelectorAll('.muscle-region.is-active-hover').forEach(function (g) {
          g.classList.remove('is-active-hover');
        });
      };
      group.addEventListener('mouseenter', activate);
      group.addEventListener('mouseleave', clearHover);
      group.addEventListener('click', function () {
        activate();
        if (scope === 'lifts' && mKey) {
          const sel = document.getElementById('liftPrimaryMuscle');
          if (sel && sel.querySelector('option[value="' + mKey + '"]')) {
            sel.value = mKey;
          }
        }
      });
    });
  }

  /* ----------------------- Navigation ----------------------- */
  function setActivePage(page) {
    state.activePage = page;
    document.querySelectorAll('.page-section').forEach(function (sec) {
      sec.classList.toggle('hidden', sec.id !== 'page-' + page);
    });
    document.querySelectorAll('.nav-btn').forEach(function (btn) {
      btn.classList.toggle('active', btn.getAttribute('data-nav') === page);
    });
    if (page === 'analytics') {
      renderAnalyticsPage();
    } else if (page === 'nutrition') {
      renderNutritionSummary();
      populateTargetsForm();
    }
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  /* ----------------------- Intake Session Persistence ----------------------- */
  function saveIntakeSessionToStorage() {
    try {
      const snapshot = {
        sessionId: state.intake.sessionId,
        messages: state.intake.messages.slice(-40),
        collectedState: state.intake.collectedState,
        missingFields: state.intake.missingFields,
        isComplete: state.intake.isComplete,
        draftPlan: state.intake.draftPlan,
        draftPlanId: state.intake.draftPlanId,
        draftQuarterLabel: state.intake.draftQuarterLabel,
        draftSandowReport: state.intake.draftSandowReport,
        latestSandowAssessment: state.intake.latestSandowAssessment,
      };
      sessionStorage.setItem(INTAKE_STORAGE_KEY, JSON.stringify(snapshot));
    } catch (_e) {
      // Ignore sessionStorage restrictions
    }
  }

  function loadIntakeSessionFromStorage() {
    try {
      const raw = sessionStorage.getItem(INTAKE_STORAGE_KEY);
      if (!raw) return false;
      const parsed = JSON.parse(raw);
      if (!parsed || !Array.isArray(parsed.messages) || parsed.messages.length === 0) return false;
      state.intake.sessionId = parsed.sessionId || null;
      state.intake.messages = parsed.messages;
      state.intake.collectedState = parsed.collectedState || {};
      state.intake.missingFields = Array.isArray(parsed.missingFields) ? parsed.missingFields : [];
      state.intake.isComplete = Boolean(parsed.isComplete);
      state.intake.draftPlan = parsed.draftPlan || null;
      state.intake.draftPlanId = parsed.draftPlanId || null;
      state.intake.draftQuarterLabel = parsed.draftQuarterLabel || null;
      state.intake.draftSandowReport = parsed.draftSandowReport || null;
      state.intake.latestSandowAssessment = parsed.latestSandowAssessment || null;
      return true;
    } catch (_e) {
      return false;
    }
  }

  function clearIntakeSessionStorage() {
    try {
      sessionStorage.removeItem(INTAKE_STORAGE_KEY);
    } catch (_e) {
      // Ignore
    }
  }

  /* ----------------------- Intake Page Logic & Renderers ----------------------- */
  function readMeasurementInputs() {
    const out = {};
    MEASUREMENT_KEYS.forEach(function (k) {
      const el = document.getElementById('m_' + k);
      if (el && el.value !== '') {
        out[k] = Number(el.value);
      }
    });
    return out;
  }

  function populateMeasurementInputs(sourceObj) {
    if (!sourceObj) return;
    MEASUREMENT_KEYS.forEach(function (k) {
      const el = document.getElementById('m_' + k);
      if (el && sourceObj[k] !== undefined && sourceObj[k] !== null && sourceObj[k] !== '') {
        el.value = sourceObj[k];
      }
    });
  }

  function renderPlanDaysHtml(planList) {
    if (!planList || !planList.length) {
      return '<p class="text-zinc-500 text-xs">No exercises generated yet.</p>';
    }
    const grouped = {};
    planList.forEach(function (ex) {
      const day = ex.day_name || 'Day 1';
      if (!grouped[day]) grouped[day] = [];
      grouped[day].push(ex);
    });

    return Object.keys(grouped)
      .map(function (day) {
        const rowsHtml = grouped[day]
          .map(function (ex) {
            const isCompound = String(ex.category || '').toLowerCase() === 'compound';
            const tagClass = isCompound
              ? 'bg-amber-500/20 text-amber-700 dark:text-sandow-gold border-amber-500/30'
              : 'bg-sky-500/15 text-sky-600 dark:text-sky-300 border-sky-500/30';
            return (
              '<div class="flex items-start justify-between gap-2 py-2 border-t border-zinc-200/70 dark:border-zinc-800/80">' +
              '<div class="min-w-0">' +
              '<div class="font-semibold text-xs sm:text-sm flex flex-wrap items-center gap-1.5">' +
              '<span>' + escapeHtml(ex.exercise_name) + '</span>' +
              '<span class="text-[10px] uppercase px-1.5 py-0.5 rounded border ' + tagClass + '">' +
              escapeHtml(ex.category || 'compound') + '</span>' +
              '</div>' +
              '<div class="text-[11px] text-zinc-500 dark:text-zinc-400 mt-0.5">' +
              escapeHtml(ex.target_muscles_csv || '') +
              (ex.notes ? ' · ' + escapeHtml(ex.notes) : '') +
              '</div>' +
              '</div>' +
              '<div class="text-right font-mono text-xs whitespace-nowrap shrink-0">' +
              '<div class="font-bold">' + escapeHtml(ex.sets) + ' × ' + escapeHtml(ex.reps_range) + '</div>' +
              '<div class="text-[10px] text-zinc-500">' + escapeHtml(ex.rest_seconds) + 's rest</div>' +
              '</div>' +
              '</div>'
            );
          })
          .join('');

        return (
          '<div class="rounded-xl bg-zinc-100/70 dark:bg-zinc-950/70 border border-zinc-200 dark:border-sandow-border p-3">' +
          '<div class="text-xs font-bold uppercase tracking-wider text-amber-600 dark:text-sandow-gold mb-1.5">' +
          escapeHtml(day) +
          '</div>' +
          rowsHtml +
          '</div>'
        );
      })
      .join('');
  }

  function renderIntakePillars() {
    const cs = state.intake.collectedState || {};
    const statusMap = {
      goal: Boolean(cs.goal),
      measurements: Boolean(cs.height_cm && cs.weight_kg && cs.wrist_cm && cs.chest_cm && cs.waist_cm),
      schedule: Boolean(cs.hours_per_week && cs.days_per_week),
      equipment: Boolean(cs.equipment),
      isolation_machines: Array.isArray(cs.isolation_machines),
      compound_lifts: Array.isArray(cs.compound_lifts),
    };

    let completedCount = 0;
    document.querySelectorAll('#intakePillarStrip [data-pillar]').forEach(function (el) {
      const key = el.getAttribute('data-pillar');
      const done = Boolean(statusMap[key]);
      if (done) completedCount += 1;
      el.classList.toggle('done', done);
    });

    const counterEl = document.getElementById('intakeCompletionCounter');
    if (counterEl) {
      counterEl.textContent = completedCount + ' / 6 pillars';
    }
  }

  function renderChatMessages() {
    const feed = document.getElementById('intakeChatMessages');
    if (!feed) return;
    feed.innerHTML = state.intake.messages
      .map(function (msg) {
        const isUser = msg.role === 'user';
        const rowClass = isUser ? 'chat-row-user' : 'chat-row-assistant';
        const bubbleClass = isUser ? 'chat-bubble-user' : 'chat-bubble-assistant';
        return (
          '<div class="' + rowClass + '">' +
          '<div class="' + bubbleClass + '">' + escapeHtml(msg.text) + '</div>' +
          '</div>'
        );
      })
      .join('');
    feed.scrollTop = feed.scrollHeight;
  }

  function setTypingIndicator(visible) {
    const el = document.getElementById('intakeTypingIndicator');
    if (el) el.classList.toggle('hidden', !visible);
    const feed = document.getElementById('intakeChatMessages');
    if (feed && visible) feed.scrollTop = feed.scrollHeight;
  }

  function detectQuickReplyKind() {
    if (state.intake.isComplete || state.intake.sending) return null;
    const missing = state.intake.missingFields || [];
    const cs = state.intake.collectedState || {};
    const lastCoach = state.intake.messages
      .slice()
      .reverse()
      .find(function (m) { return m.role === 'assistant'; });
    const lastText = (lastCoach && lastCoach.text || '').toLowerCase();

    // Match explicit coach question cues first when still missing
    if ((missing.includes('goal') || !cs.goal) && (lastText.includes('goal') || state.intake.messages.length <= 2)) {
      return 'goal';
    }
    if ((missing.includes('equipment') || !cs.equipment) && lastText.includes('equipment')) {
      return 'equipment';
    }
    if (missing.includes('isolation_machines') && (lastText.includes('isolation') || lastText.includes('machine'))) {
      return 'isolation_machines';
    }
    if (missing.includes('compound_lifts') && (lastText.includes('compound') || lastText.includes('powerlifting') || lastText.includes('squat'))) {
      return 'compound_lifts';
    }

    // Deterministic fallback order for bounded questions
    if (missing.includes('goal') || !cs.goal) return 'goal';
    if (missing.includes('equipment') || !cs.equipment) {
      // Show equipment chips once measurements & schedule are collected (or if measurements already filled)
      if (!missing.includes('wrist_cm') && !missing.includes('hours_per_week')) {
        return 'equipment';
      }
    }
    if (missing.includes('isolation_machines') && !missing.includes('equipment')) {
      return 'isolation_machines';
    }
    if (missing.includes('compound_lifts') && !missing.includes('equipment')) {
      return 'compound_lifts';
    }
    return null;
  }

  function renderQuickReplies() {
    const panel = document.getElementById('intakeQuickReplies');
    const labelEl = document.getElementById('intakeQuickReplyLabel');
    const chipsWrap = document.getElementById('intakeQuickReplyChips');
    const multiBtn = document.getElementById('intakeMultiSendBtn');
    if (!panel || !chipsWrap) return;

    const kind = detectQuickReplyKind();
    if (!kind || !QUICK_REPLY_PRESETS[kind]) {
      panel.classList.add('hidden');
      state.intake.multiSelectKind = null;
      state.intake.multiSelectedValues = [];
      return;
    }

    const preset = QUICK_REPLY_PRESETS[kind];
    if (state.intake.multiSelectKind !== kind) {
      state.intake.multiSelectKind = kind;
      state.intake.multiSelectedValues = [];
    }

    panel.classList.remove('hidden');
    labelEl.textContent = preset.label;
    chipsWrap.innerHTML = '';

    if (preset.multi) {
      multiBtn.classList.remove('hidden');
      multiBtn.textContent = 'Send Selected (' + state.intake.multiSelectedValues.length + ')';
      multiBtn.disabled = state.intake.multiSelectedValues.length === 0;
    } else {
      multiBtn.classList.add('hidden');
    }

    preset.options.forEach(function (opt) {
      const btn = document.createElement('button');
      btn.type = 'button';
      const isSelected = preset.multi && state.intake.multiSelectedValues.includes(opt.value);
      btn.className = 'quick-chip' + (isSelected ? ' selected' : '');
      btn.textContent = opt.label;
      btn.addEventListener('click', function () {
        if (preset.multi) {
          const idx = state.intake.multiSelectedValues.indexOf(opt.value);
          if (idx === -1) {
            if (opt.value === 'none') {
              state.intake.multiSelectedValues = ['none'];
            } else {
              state.intake.multiSelectedValues = state.intake.multiSelectedValues.filter(function (v) { return v !== 'none'; });
              state.intake.multiSelectedValues.push(opt.value);
            }
          } else {
            state.intake.multiSelectedValues.splice(idx, 1);
          }
          renderQuickReplies();
        } else {
          const patch = {};
          patch[kind] = opt.value;
          sendIntakeChatMessage(opt.text, patch);
        }
      });
      chipsWrap.appendChild(btn);
    });
  }

  function renderDraftPlanCard() {
    const card = document.getElementById('intakeDraftPlanCard');
    const container = document.getElementById('draftPlanDaysContainer');
    const quarterBadge = document.getElementById('draftQuarterBadge');
    if (!card || !container) return;

    if (state.intake.isComplete && state.intake.draftPlan && state.intake.draftPlan.length > 0) {
      card.classList.remove('hidden');
      quarterBadge.textContent = state.intake.draftQuarterLabel || 'Quarterly Plan';
      container.innerHTML = renderPlanDaysHtml(state.intake.draftPlan);
    } else {
      card.classList.add('hidden');
    }
  }

  function renderSandowReport(report) {
    if (!report) return;
    const harmony = report.harmony_score;
    document.getElementById('sandowHarmonyScore').textContent =
      harmony !== undefined && harmony !== null ? harmony : '--';

    if (report.mannequin_status) {
      applyMannequinStates('intake', report.mannequin_status);
    }

    // Priority strip + V-taper
    const strip = document.getElementById('sandowPriorityStrip');
    const pills = [];
    if (report.v_taper_ratio) {
      pills.push(
        '<span class="px-2 py-0.5 rounded-full bg-zinc-200 dark:bg-zinc-800 font-mono">V-Taper: <strong>' +
        escapeHtml(report.v_taper_ratio) + '</strong> (Ideal 1.43)</span>'
      );
    }
    const focusMuscles = report.recommended_focus_muscles || report.priority_muscles || [];
    focusMuscles.forEach(function (m) {
      pills.push(
        '<span class="px-2 py-0.5 rounded-full bg-red-500/15 text-red-500 border border-red-500/30 font-semibold">Focus: ' +
        escapeHtml(m.replace(/_/g, ' ')) + '</span>'
      );
    });
    if (pills.length) {
      strip.innerHTML = pills.join('');
      strip.classList.remove('hidden');
    }

    // Golden Cut Comparison Table
    const tableWrap = document.getElementById('sandowTableWrap');
    const tbody = document.getElementById('sandowComparisonBody');
    const rows = report.comparison_table || [];
    if (rows.length > 0) {
      tableWrap.classList.remove('hidden');
      tbody.innerHTML = rows
        .map(function (r) {
          const actualStr = r.actual_cm !== null && r.actual_cm !== undefined ? r.actual_cm + ' cm' : '—';
          const idealStr = r.ideal_cm !== null && r.ideal_cm !== undefined ? r.ideal_cm + ' cm' : '—';
          const pct = r.pct_of_ideal !== null && r.pct_of_ideal !== undefined ? r.pct_of_ideal : null;
          const barWidth = pct !== null ? Math.max(0, Math.min(100, pct)) : 0;

          let badgeHtml = '<span class="text-zinc-500">—</span>';
          let barColor = 'bg-zinc-500';
          let rowBg = '';
          if (r.status === 'lagging') {
            badgeHtml = '<span class="px-1.5 py-0.5 rounded bg-red-500/20 text-red-400 font-bold">#' + escapeHtml(r.priority_rank) + ' Lagging</span>';
            barColor = 'bg-red-400';
            rowBg = 'bg-red-500/5';
          } else if (r.status === 'above_ideal_trim') {
            badgeHtml = '<span class="px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-400 font-bold">#' + escapeHtml(r.priority_rank) + ' Trim</span>';
            barColor = 'bg-amber-400';
            rowBg = 'bg-amber-500/5';
          } else if (r.status === 'on_target') {
            badgeHtml = '<span class="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-400 font-semibold">Ideal</span>';
            barColor = 'bg-emerald-400';
          } else if (r.status === 'dominant') {
            badgeHtml = '<span class="px-1.5 py-0.5 rounded bg-blue-500/15 text-blue-400 font-semibold">Strong</span>';
            barColor = 'bg-blue-400';
          } else if (r.status === 'leaner_than_ideal') {
            badgeHtml = '<span class="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-400 font-semibold">Lean</span>';
            barColor = 'bg-emerald-400';
          }

          return (
            '<tr class="' + rowBg + '">' +
            '<td class="py-2 px-2.5 font-semibold capitalize">' + escapeHtml(r.body_part) + '</td>' +
            '<td class="py-2 px-2 text-right font-mono">' + escapeHtml(actualStr) + '</td>' +
            '<td class="py-2 px-2 text-right font-mono text-zinc-500 dark:text-zinc-400">' + escapeHtml(idealStr) + '</td>' +
            '<td class="py-2 px-2 text-right font-mono">' +
            (pct !== null
              ? '<div>' + escapeHtml(pct) + '%</div><div class="w-14 ml-auto h-1 rounded-full bg-zinc-200 dark:bg-zinc-800 overflow-hidden mt-0.5"><div class="h-full ' + barColor + '" style="width:' + barWidth + '%"></div></div>'
              : '—') +
            '</td>' +
            '<td class="py-2 px-2.5 text-right whitespace-nowrap text-[10px]">' + badgeHtml + '</td>' +
            '</tr>'
          );
        })
        .join('');
    }

    // Visual notes, observations, posture cues & disclaimer
    const resultBox = document.getElementById('visionResultBox');
    const assessmentText = document.getElementById('visionAssessmentText');
    const obsList = document.getElementById('visionObservationsList');
    const disclaimerEl = document.getElementById('visionDisclaimerText');

    const bullets = []
      .concat(report.symmetry_observations || [])
      .concat((report.posture_cues || []).map(function (c) { return 'Posture cue: ' + c; }));

    if (report.visual_assessment_md || bullets.length || report.disclaimer) {
      resultBox.classList.remove('hidden');
      assessmentText.textContent = report.visual_assessment_md || '';
      obsList.innerHTML = bullets.map(function (b) { return '<li>' + escapeHtml(b) + '</li>'; }).join('');
      disclaimerEl.textContent = report.disclaimer || '';
    }
  }

  function startFreshIntakeConversation(announceRerun) {
    clearIntakeSessionStorage();
    const qs = getQuarterlyStatus_();
    const greeting = announceRerun
      ? 'Starting a fresh quarterly SandowOS intake! Let\'s recalibrate your plan for the next 90 days.\n\nFirst, what is your primary goal right now?'
      : qs.isDue
        ? 'Your 90-day quarterly check-in is due (' + qs.nextDue + '). Let\'s update your goals, measurements, schedule, and equipment so I can build your next quarterly plan.\n\nFirst, what is your primary goal for this quarter?'
        : qs.isInitial
          ? 'Welcome to SandowOS! I\'m your classical strength & proportion coach. In a few quick turns I\'ll collect your goal, measurements (including wrist for Eugen Sandow ratios), weekly schedule, equipment, and preferred lifts—then build your quarterly TrainingPlan.\n\nTo start: what is your primary fitness goal?'
          : 'Your current quarterly plan is active until ' + qs.nextDue + '. Ask me to tweak your split, upload a fresh Sandow check-in photo on the right, or click "Rerun Quarterly Intake" anytime to rebuild your plan.';

    state.intake.sessionId = 'intake-' + Date.now();
    state.intake.collectedState = {};
    state.intake.missingFields = [
      'goal', 'height_cm', 'weight_kg', 'wrist_cm', 'chest_cm', 'waist_cm',
      'hours_per_week', 'days_per_week', 'equipment', 'isolation_machines', 'compound_lifts'
    ];
    state.intake.isComplete = false;
    state.intake.draftPlan = null;
    state.intake.draftPlanId = null;
    state.intake.draftQuarterLabel = null;
    state.intake.draftSandowReport = null;
    state.intake.messages = [{ role: 'assistant', text: greeting }];

    saveIntakeSessionToStorage();
    renderChatMessages();
    renderIntakePillars();
    renderQuickReplies();
    renderDraftPlanCard();
  }

  async function sendIntakeChatMessage(messageText, optimisticStatePatch) {
    const text = String(messageText || '').trim();
    if (!text || state.intake.sending) return;

    // Merge any manually entered measurements from the right-hand card + optimistic chip selections
    const manualMeasurements = readMeasurementInputs();
    state.intake.collectedState = Object.assign(
      {},
      manualMeasurements,
      state.intake.collectedState,
      optimisticStatePatch || {}
    );

    state.intake.messages.push({ role: 'user', text: text });
    state.intake.sending = true;
    renderChatMessages();
    renderQuickReplies();
    setTypingIndicator(true);
    saveIntakeSessionToStorage();

    const sendBtn = document.getElementById('intakeChatSendBtn');
    const inputEl = document.getElementById('intakeChatInput');
    if (sendBtn) sendBtn.disabled = true;
    if (inputEl) inputEl.value = '';

    try {
      const resp = await rpc('intakeChatTurn', {
        session_id: state.intake.sessionId,
        message: text,
        collected_state: state.intake.collectedState,
        sandow_assessment: state.intake.latestSandowAssessment || null,
      });

      state.intake.sessionId = resp.session_id || state.intake.sessionId;
      state.intake.collectedState = resp.collected_state || state.intake.collectedState;
      state.intake.missingFields = Array.isArray(resp.missing_fields) ? resp.missing_fields : [];
      state.intake.isComplete = Boolean(resp.is_complete);
      state.intake.messages.push({
        role: 'assistant',
        text: resp.assistant_reply || 'Got it!',
      });

      // Sync newly extracted measurements into right-hand Sandow form
      populateMeasurementInputs(state.intake.collectedState);

      if (resp.sandow_report) {
        state.intake.draftSandowReport = resp.sandow_report;
        renderSandowReport(resp.sandow_report);
      }

      if (resp.is_complete && Array.isArray(resp.training_plan) && resp.training_plan.length > 0) {
        state.intake.draftPlan = resp.training_plan;
        state.intake.draftPlanId = resp.plan_id;
        state.intake.draftQuarterLabel = resp.quarter_label;
        showToast('Quarterly TrainingPlan generated! Review and click "Approve & Save Plan".', 'ok');
      }
    } catch (err) {
      state.intake.messages.push({
        role: 'assistant',
        text: 'Sorry, I hit a snag reaching the AI coach: ' + err.message + '. Please try sending that again.',
      });
      showToast('Intake chat error: ' + err.message, 'error');
    } finally {
      state.intake.sending = false;
      setTypingIndicator(false);
      if (sendBtn) sendBtn.disabled = false;
      renderChatMessages();
      renderIntakePillars();
      renderQuickReplies();
      renderDraftPlanCard();
      saveIntakeSessionToStorage();
      if (inputEl) inputEl.focus();
    }
  }

  function renderIntakePage() {
    const p = state.profile || {};
    populateMeasurementInputs(p);

    const savedSandow = safeJsonParse(p.sandow_report_json, null);
    if (state.intake.latestSandowAssessment) {
      renderSandowReport(state.intake.latestSandowAssessment);
    } else if (state.intake.draftSandowReport) {
      renderSandowReport(state.intake.draftSandowReport);
    } else if (savedSandow && (savedSandow.comparison_table || savedSandow.harmony_score !== undefined)) {
      renderSandowReport(savedSandow);
    }

    renderTrainingPlan();

    if (state.intake.messages.length === 0) {
      const restored = loadIntakeSessionFromStorage();
      if (!restored) {
        startFreshIntakeConversation(false);
        return;
      }
    }
    renderChatMessages();
    renderIntakePillars();
    renderQuickReplies();
    renderDraftPlanCard();
  }

  function renderTrainingPlan() {
    const container = document.getElementById('trainingPlanContainer');
    const select = document.getElementById('planExerciseSelect');
    select.innerHTML = '<option value="">-- Select from active quarterly plan --</option>';

    if (!state.trainingPlan || state.trainingPlan.length === 0) {
      container.innerHTML = '<p class="text-zinc-500 text-xs">Complete the intake conversation above to generate and approve your quarterly split.</p>';
      renderTodayPlanExercises();
      return;
    }

    document.getElementById('planQuarterLabel').textContent = state.trainingPlan[0].quarter_label || 'Active';

    state.trainingPlan.forEach(function (ex, idx) {
      const opt = document.createElement('option');
      opt.value = String(idx);
      opt.textContent = (ex.day_name || 'Day 1') + ' — ' + ex.exercise_name + ' (' + ex.sets + 'x' + ex.reps_range + ')';
      select.appendChild(opt);
    });

    container.innerHTML = renderPlanDaysHtml(state.trainingPlan);
    renderTodayPlanExercises();
  }

  /* ----------------------- Track Lifts, Steppers, Rest Timer & Audio ----------------------- */
  function populateExerciseCatalog() {
    const list = document.getElementById('exerciseCatalogList');
    if (!list) return;
    const seen = {};
    const names = [];
    (state.trainingPlan || []).forEach(function (ex) {
      if (ex.exercise_name && !seen[ex.exercise_name.toLowerCase()]) {
        seen[ex.exercise_name.toLowerCase()] = true;
        names.push(ex.exercise_name);
      }
    });
    EXERCISE_CATALOG.forEach(function (ex) {
      if (!seen[ex.name.toLowerCase()]) {
        seen[ex.name.toLowerCase()] = true;
        names.push(ex.name);
      }
    });
    list.innerHTML = names.map(function (n) { return '<option value="' + escapeHtml(n) + '"></option>'; }).join('');
  }

  function updateAutoTimestampBadge() {
    const badge = document.getElementById('liftAutoTimeBadge');
    if (!badge) return;
    if (state.liftsUi.customTimeEnabled) {
      const val = document.getElementById('liftCustomTimestamp').value;
      badge.textContent = val ? 'Custom time: ' + val.replace('T', ' ') : 'Custom time';
    } else {
      const now = new Date();
      badge.textContent =
        'Auto: ' +
        now.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) +
        ', ' +
        now.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
    }
  }

  function mapMuscleToAnatomicalPrimary(raw) {
    const expanded = MUSCLE_ALIAS_EXPANSION[String(raw || '').trim().toLowerCase()];
    return (expanded && expanded[0]) || 'chest';
  }

  function countTodaySetsForExercise(exerciseName) {
    const target = String(exerciseName || '').trim().toLowerCase();
    if (!target) return 0;
    const todayPrefix = new Date().toISOString().slice(0, 10);
    return (state.liftLogs || []).filter(function (row) {
      return (
        String(row.exercise_name || '').trim().toLowerCase() === target &&
        String(row.timestamp_iso || '').startsWith(todayPrefix)
      );
    }).length;
  }

  function updatePreviousLiftHint(exerciseName) {
    const hintBtn = document.getElementById('previousLiftHint');
    if (!hintBtn) return;
    const target = String(exerciseName || '').trim().toLowerCase();
    if (!target) {
      hintBtn.classList.add('hidden');
      state.liftsUi.lastPreviousEntry = null;
      return;
    }

    const matches = (state.liftLogs || []).filter(function (row) {
      return String(row.exercise_name || '').trim().toLowerCase() === target;
    });
    if (!matches.length) {
      hintBtn.classList.add('hidden');
      state.liftsUi.lastPreviousEntry = null;
      return;
    }

    const last = matches[matches.length - 1];
    state.liftsUi.lastPreviousEntry = last;
    const weightKg = Number(last.weight_kg || 0);
    const displayWeight =
      state.liftsUi.weightUnit === 'lb'
        ? Math.round(weightKg * KG_TO_LB * 2) / 2 + ' lb'
        : weightKg + ' kg';
    const dateStr = String(last.timestamp_iso || '').slice(5, 10);
    hintBtn.textContent =
      'Previous: ' + displayWeight + ' × ' + last.reps + ' reps' +
      (last.rpe ? ' (RPE ' + last.rpe + ')' : '') +
      (dateStr ? ' · ' + dateStr : '') + ' — tap to fill';
    hintBtn.classList.remove('hidden');
  }

  function selectExerciseForLogging(exObj) {
    if (!exObj) return;
    const name = exObj.exercise_name || exObj.name || '';
    const rawMuscles = exObj.target_muscles_csv
      ? String(exObj.target_muscles_csv).split(',').map(function (s) { return s.trim(); }).filter(Boolean)
      : [exObj.primary || 'chest'].concat(exObj.secondary || []);

    const primary = mapMuscleToAnatomicalPrimary(rawMuscles[0]);
    const secondaries = [];
    rawMuscles.slice(1).forEach(function (m) {
      (MUSCLE_ALIAS_EXPANSION[m.toLowerCase()] || [m.toLowerCase()]).forEach(function (am) {
        if (am !== primary && secondaries.indexOf(am) === -1 && MUSCLE_LABELS[am]) {
          secondaries.push(am);
        }
      });
    });

    const restSec = Number(exObj.rest_seconds || exObj.rest || 90);
    const completedToday = countTodaySetsForExercise(name);

    state.liftsUi.selectedExerciseName = name;
    document.getElementById('liftExerciseName').value = name;
    document.getElementById('liftPrimaryMuscle').value = primary;
    document.getElementById('liftSecondaryMuscles').value = secondaries.join(',');
    document.getElementById('liftSetNumber').value = completedToday + 1;
    document.getElementById('liftSetNumInline').textContent = String(completedToday + 1);
    document.getElementById('liftRestPlanned').value = restSec;

    if (exObj.reps_range) {
      const firstRep = parseInt(String(exObj.reps_range), 10);
      if (!isNaN(firstRep) && firstRep > 0) {
        document.getElementById('liftReps').value = firstRep;
      }
    }

    setRestTimerTarget(restSec, false);
    updatePreviousLiftHint(name);
    renderTodayPlanExercises();
  }

  function renderTodayPlanExercises() {
    const tabsWrap = document.getElementById('planDayTabs');
    const cardsWrap = document.getElementById('todayPlanExercises');
    if (!tabsWrap || !cardsWrap) return;

    const plan = state.trainingPlan || [];
    if (!plan.length) {
      tabsWrap.innerHTML = '';
      cardsWrap.innerHTML =
        '<div class="text-xs text-zinc-500 col-span-full py-2">No quarterly TrainingPlan active yet — search a custom exercise below or complete Intake.</div>';
      return;
    }

    const days = [];
    plan.forEach(function (ex) {
      const d = ex.day_name || 'Day 1';
      if (days.indexOf(d) === -1) days.push(d);
    });

    if (!state.liftsUi.activePlanDay || days.indexOf(state.liftsUi.activePlanDay) === -1) {
      state.liftsUi.activePlanDay = days[0];
    }

    tabsWrap.innerHTML = days
      .map(function (day, idx) {
        const active = day === state.liftsUi.activePlanDay;
        const shortLabel = day.split('—')[0].trim() || ('Day ' + (idx + 1));
        return (
          '<button type="button" data-plan-day="' + escapeHtml(day) + '" class="px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition ' +
          (active
            ? 'bg-sandow-gold text-zinc-950 border-sandow-gold'
            : 'border-zinc-300 dark:border-zinc-700 text-zinc-500 dark:text-zinc-400 hover:border-sandow-gold') +
          '">' + escapeHtml(shortLabel) + '</button>'
        );
      })
      .join('');

    tabsWrap.querySelectorAll('[data-plan-day]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.liftsUi.activePlanDay = btn.getAttribute('data-plan-day');
        renderTodayPlanExercises();
      });
    });

    const dayExercises = plan.filter(function (ex) {
      return (ex.day_name || 'Day 1') === state.liftsUi.activePlanDay;
    });

    cardsWrap.innerHTML = '';
    dayExercises.forEach(function (ex) {
      const doneSets = countTodaySetsForExercise(ex.exercise_name);
      const isSelected =
        state.liftsUi.selectedExerciseName &&
        state.liftsUi.selectedExerciseName.toLowerCase() === String(ex.exercise_name || '').toLowerCase();

      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'plan-ex-card' + (isSelected ? ' selected' : '');
      btn.innerHTML =
        '<div class="flex items-start justify-between gap-2">' +
        '<div class="font-semibold text-xs leading-snug">' + escapeHtml(ex.exercise_name) + '</div>' +
        '<span class="font-mono text-[10px] px-1.5 py-0.5 rounded ' +
        (doneSets >= Number(ex.sets || 3)
          ? 'bg-emerald-500/20 text-emerald-400 font-bold'
          : 'bg-zinc-200 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-300') +
        '">' + doneSets + '/' + escapeHtml(ex.sets) + '</span>' +
        '</div>' +
        '<div class="text-[10px] text-zinc-500 dark:text-zinc-400 mt-1 flex items-center justify-between">' +
        '<span>' + escapeHtml(ex.reps_range) + ' reps · ' + escapeHtml(ex.rest_seconds) + 's rest</span>' +
        '<span class="uppercase text-amber-600 dark:text-sandow-gold">' + escapeHtml(ex.category) + '</span>' +
        '</div>';
      btn.addEventListener('click', function () {
        selectExerciseForLogging(ex);
      });
      cardsWrap.appendChild(btn);
    });
  }

  function setWeightUnit(newUnit) {
    if (state.liftsUi.weightUnit === newUnit) return;
    const input = document.getElementById('liftWeightInput');
    const currentVal = Number(input.value || 0);
    if (currentVal > 0) {
      const converted =
        newUnit === 'lb'
          ? Math.round((currentVal * KG_TO_LB) * 2) / 2
          : Math.round((currentVal / KG_TO_LB) * 2) / 2;
      input.value = converted;
    }
    state.liftsUi.weightUnit = newUnit;
    const isKg = newUnit === 'kg';
    document.getElementById('liftWeightUnitLabel').textContent = newUnit;
    document.getElementById('liftWeightStepHint').textContent = isKg ? '±2.5 kg' : '±5 lb';
    document.getElementById('unitKgBtn').className =
      'px-3 py-1 rounded-lg transition ' + (isKg ? 'bg-sandow-gold text-zinc-950' : 'text-zinc-500 dark:text-zinc-400');
    document.getElementById('unitLbBtn').className =
      'px-3 py-1 rounded-lg transition ' + (!isKg ? 'bg-sandow-gold text-zinc-950' : 'text-zinc-500 dark:text-zinc-400');
    updatePreviousLiftHint(document.getElementById('liftExerciseName').value);
    renderLiftLogs();
  }

  /* ----------------------- Circular Rest Timer + Web Audio + Vibration ----------------------- */
  function formatMmSs(totalSec) {
    const clamped = Math.max(0, Math.round(totalSec));
    const m = String(Math.floor(clamped / 60)).padStart(2, '0');
    const s = String(clamped % 60).padStart(2, '0');
    return m + ':' + s;
  }

  function playRestCompleteAlert() {
    // Visual pulse on the circular ring
    const circle = document.getElementById('restCircleWrap');
    if (circle) {
      circle.classList.remove('rest-complete-pulse');
      void circle.offsetWidth;
      circle.classList.add('rest-complete-pulse');
    }

    // Optional browser Vibration API
    if (state.restTimer.soundEnabled && typeof navigator !== 'undefined' && typeof navigator.vibrate === 'function') {
      try {
        navigator.vibrate([180, 90, 180, 90, 260]);
      } catch (_e) {
        // Ignore unsupported browser vibration
      }
    }

    // Web Audio API triple chime beep
    if (!state.restTimer.soundEnabled) return;
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const notes = [880, 880, 1174.66]; // A5, A5, D6
      notes.forEach(function (freq, idx) {
        const startAt = ctx.currentTime + idx * 0.22;
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(freq, startAt);
        gain.gain.setValueAtTime(0.001, startAt);
        gain.gain.exponentialRampToValueAtTime(0.22, startAt + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.001, startAt + 0.19);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(startAt);
        osc.stop(startAt + 0.2);
      });
    } catch (_e) {
      // Ignore if autoplay blocked
    }
  }

  function renderRestTimerUi() {
    const rt = state.restTimer;
    const displayEl = document.getElementById('restTimerDisplay');
    const statusEl = document.getElementById('restTimerStatus');
    const ringEl = document.getElementById('restRingProgress');
    const toggleBtn = document.getElementById('restTimerToggle');
    const modeBtn = document.getElementById('restModeSwitchBtn');
    const subtitleEl = document.getElementById('restModeSubtitle');

    if (!displayEl || !ringEl) return;

    const isCountdown = rt.mode === 'countdown';
    const shownSec = isCountdown ? rt.remainingSeconds : rt.elapsedSeconds;
    displayEl.textContent = formatMmSs(shownSec);

    let progress = 1;
    if (isCountdown) {
      progress = rt.targetSeconds > 0 ? rt.remainingSeconds / rt.targetSeconds : 0;
    } else {
      progress = (rt.elapsedSeconds % 60) / 60;
    }
    const dashOffset = REST_RING_CIRCUMFERENCE * (1 - Math.max(0, Math.min(1, progress)));
    ringEl.style.strokeDasharray = String(REST_RING_CIRCUMFERENCE.toFixed(2));
    ringEl.style.strokeDashoffset = String(dashOffset.toFixed(2));
    ringEl.style.stroke = isCountdown && rt.remainingSeconds === 0 ? '#10b981' : '#f5c451';

    if (toggleBtn) toggleBtn.textContent = rt.running ? 'Pause' : 'Start';
    if (modeBtn) modeBtn.textContent = isCountdown ? 'Stopwatch' : 'Countdown';
    if (subtitleEl) {
      subtitleEl.textContent = isCountdown
        ? 'Countdown (' + rt.targetSeconds + 's target) · Auto-starts on Log Set'
        : 'Stopwatch · Tracks elapsed break time';
    }
    if (statusEl) {
      if (isCountdown && rt.remainingSeconds === 0 && !rt.running) {
        statusEl.textContent = 'Next Set!';
        statusEl.className = 'text-[11px] uppercase tracking-widest font-bold text-emerald-400 mt-0.5';
      } else {
        statusEl.textContent = rt.running ? (isCountdown ? 'Resting' : 'Running') : 'Ready';
        statusEl.className = 'text-[11px] uppercase tracking-widest text-zinc-500 dark:text-zinc-400 mt-0.5';
      }
    }

    document.querySelectorAll('.rest-preset-btn[data-preset]').forEach(function (btn) {
      btn.classList.toggle('active', Number(btn.getAttribute('data-preset')) === rt.targetSeconds);
    });
  }

  function stopRestTimer() {
    if (state.restTimer.intervalId) {
      clearInterval(state.restTimer.intervalId);
      state.restTimer.intervalId = null;
    }
    state.restTimer.running = false;
    renderRestTimerUi();
  }

  function startRestTimer() {
    if (state.restTimer.running) return;
    if (state.restTimer.mode === 'countdown' && state.restTimer.remainingSeconds <= 0) {
      state.restTimer.remainingSeconds = state.restTimer.targetSeconds || 90;
    }
    state.restTimer.running = true;
    renderRestTimerUi();

    state.restTimer.intervalId = setInterval(function () {
      const rt = state.restTimer;
      if (rt.mode === 'countdown') {
        rt.remainingSeconds = Math.max(0, rt.remainingSeconds - 1);
        rt.elapsedSeconds += 1;
        if (rt.remainingSeconds === 0) {
          stopRestTimer();
          playRestCompleteAlert();
          showToast('Break complete — time for your next set!', 'ok');
          return;
        }
      } else {
        rt.elapsedSeconds += 1;
      }
      renderRestTimerUi();
    }, 1000);
  }

  function setRestTimerTarget(seconds, autoStart) {
    const target = Math.max(15, Math.min(600, Math.round(Number(seconds || 90))));
    stopRestTimer();
    state.restTimer.mode = 'countdown';
    state.restTimer.targetSeconds = target;
    state.restTimer.remainingSeconds = target;
    state.restTimer.elapsedSeconds = 0;
    renderRestTimerUi();
    if (autoStart) {
      startRestTimer();
    }
  }

  function updateLiftsMannequin() {
    renderRollingMannequin('lifts', state.rolling10dMuscles);
  }

  function renderLiftLogs() {
    const tbody = document.getElementById('liftLogsTableBody');
    const countEl = document.getElementById('liftCountBadge');
    const logs = state.liftLogs || [];
    countEl.textContent = logs.length + ' sets';

    if (logs.length === 0) {
      tbody.innerHTML = '<tr><td colspan="6" class="py-4 text-center text-zinc-500">No sets logged yet.</td></tr>';
      return;
    }

    const useLb = state.liftsUi.weightUnit === 'lb';
    tbody.innerHTML = logs
      .slice(-25)
      .reverse()
      .map(function (row) {
        const ts = String(row.timestamp_iso || '').slice(5, 16).replace('T', ' ');
        const kg = Number(row.weight_kg || 0);
        const loadStr = useLb
          ? (Math.round(kg * KG_TO_LB * 10) / 10) + 'lb'
          : kg + 'kg';
        const muscleLabel = MUSCLE_LABELS[row.muscle_group_primary] || row.muscle_group_primary;
        return (
          '<tr>' +
          '<td class="py-2 pr-3 font-medium">' + escapeHtml(row.exercise_name) + '</td>' +
          '<td class="py-2 pr-3 text-amber-600 dark:text-sandow-gold">' + escapeHtml(muscleLabel) + '</td>' +
          '<td class="py-2 pr-3 font-mono">#' + escapeHtml(row.set_number) + '</td>' +
          '<td class="py-2 pr-3 font-mono">' + escapeHtml(loadStr) + ' × ' + escapeHtml(row.reps) + '</td>' +
          '<td class="py-2 pr-3 font-mono">' + escapeHtml(row.rpe || '-') + '</td>' +
          '<td class="py-2 text-zinc-500 font-mono">' + escapeHtml(ts) + '</td>' +
          '</tr>'
        );
      })
      .join('');
  }

  /* ----------------------- Nutrition Page Logic & Renderers ----------------------- */
  function getLocalDateIso(dateObj) {
    const d = dateObj || new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return y + '-' + m + '-' + day;
  }

  function shiftDateIso(dateIso, deltaDays) {
    const parts = String(dateIso || getLocalDateIso()).split('-').map(Number);
    const dt = new Date(parts[0], (parts[1] || 1) - 1, (parts[2] || 1) + Number(deltaDays || 0));
    return getLocalDateIso(dt);
  }

  function getLocalDayBoundsIso(dateIso) {
    const parts = String(dateIso || getLocalDateIso()).split('-').map(Number);
    const start = new Date(parts[0], (parts[1] || 1) - 1, parts[2] || 1, 0, 0, 0, 0);
    const end = new Date(parts[0], (parts[1] || 1) - 1, parts[2] || 1, 23, 59, 59, 999);
    return { start_iso: start.toISOString(), end_iso: end.toISOString() };
  }

  function buildTimestampForSelectedDate(dateIso) {
    const todayIso = getLocalDateIso();
    if (!dateIso || dateIso === todayIso) {
      return new Date().toISOString();
    }
    const parts = String(dateIso).split('-').map(Number);
    const now = new Date();
    const dt = new Date(
      parts[0],
      (parts[1] || 1) - 1,
      parts[2] || 1,
      now.getHours(),
      now.getMinutes(),
      now.getSeconds()
    );
    return dt.toISOString();
  }

  function formatNutritionDateLabel(dateIso) {
    const today = getLocalDateIso();
    if (dateIso === today) return 'Today';
    if (dateIso === shiftDateIso(today, -1)) return 'Yesterday';
    const parts = String(dateIso || today).split('-').map(Number);
    const dt = new Date(parts[0], (parts[1] || 1) - 1, parts[2] || 1);
    return dt.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
  }

  function formatLocalTimeFromIso(isoStr) {
    const ms = Date.parse(isoStr || '');
    if (isNaN(ms)) return '--:--';
    return new Date(ms).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
  }

  function defaultMealTypeForNow() {
    const h = new Date().getHours();
    if (h < 11) return 'breakfast';
    if (h < 15) return 'lunch';
    if (h < 17) return 'snack';
    return 'dinner';
  }

  function round1(val) {
    const n = Number(val || 0);
    if (isNaN(n) || !isFinite(n)) return 0;
    return Math.round(Math.max(0, n) * 10) / 10;
  }

  function getConfidenceMeta(score) {
    const n = Number(score);
    const safe = isNaN(n) || !isFinite(n) ? 0.75 : Math.max(0, Math.min(1, n));
    const pct = Math.round(safe * 100);
    if (safe >= 0.8) {
      return { tier: 'high', label: 'High Confidence · ' + pct + '%', shortLabel: 'High', cls: 'confidence-high', pct: pct };
    }
    if (safe >= 0.55) {
      return { tier: 'medium', label: 'Medium Confidence · ' + pct + '%', shortLabel: 'Medium', cls: 'confidence-medium', pct: pct };
    }
    return { tier: 'low', label: 'Low Confidence · ' + pct + '%', shortLabel: 'Low', cls: 'confidence-low', pct: pct };
  }

  function getDefaultNutritionTargets() {
    const p = state.profile || {};
    const w = Number(p.weight_kg) > 35 && Number(p.weight_kg) < 250 ? Number(p.weight_kg) : 78;
    const goal = String(p.goal || 'gain_visual_muscle').toLowerCase();
    let cal = Math.round(w * 32 / 10) * 10;
    let pro = Math.round(w * 2.0);
    let fat = Math.round(w * 0.85);
    let fib = 35;

    if (goal === 'lose_weight') {
      cal = Math.round(w * 26 / 10) * 10;
      pro = Math.round(w * 2.2);
      fat = Math.round(w * 0.75);
      fib = 32;
    } else if (goal === 'gain_visual_muscle') {
      cal = Math.round(w * 35 / 10) * 10;
      pro = Math.round(w * 2.0);
      fat = Math.round(w * 0.9);
      fib = 35;
    } else if (goal === 'get_athletic') {
      cal = Math.round(w * 33 / 10) * 10;
      pro = Math.round(w * 1.9);
      fat = Math.round(w * 0.85);
      fib = 35;
    } else {
      cal = Math.round(w * 30 / 10) * 10;
      pro = Math.round(w * 1.8);
      fat = Math.round(w * 0.85);
      fib = 30;
    }

    const carb = Math.max(80, Math.round((cal - pro * 4 - fat * 9) / 4));
    return { calories: cal, protein_g: pro, carbs_g: carb, fat_g: fat, fiber_g: fib };
  }

  function loadCustomNutritionTargets() {
    try {
      const raw = localStorage.getItem(NUTRITION_TARGETS_STORAGE_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (parsed && Number(parsed.calories) > 0) return parsed;
    } catch (_e) {
      // Ignore storage errors
    }
    return null;
  }

  function getActiveNutritionTargets() {
    return state.nutrition.customTargets || getDefaultNutritionTargets();
  }

  function populateTargetsForm() {
    const t = getActiveNutritionTargets();
    const setVal = function (id, v) {
      const el = document.getElementById(id);
      if (el) el.value = Math.round(Number(v || 0));
    };
    setVal('targetCalInput', t.calories);
    setVal('targetProInput', t.protein_g);
    setVal('targetCarbInput', t.carbs_g);
    setVal('targetFatInput', t.fat_g);
    setVal('targetFibInput', t.fiber_g);
  }

  function setSelectedMealType(mealType) {
    const normalized = ['breakfast', 'lunch', 'dinner', 'snack'].indexOf(mealType) !== -1 ? mealType : 'lunch';
    state.nutrition.mealType = normalized;
    const hidden = document.getElementById('nutritionMealType');
    if (hidden) hidden.value = normalized;
    document.querySelectorAll('#nutritionMealTypeGroup .meal-type-pill').forEach(function (btn) {
      const active = btn.getAttribute('data-meal-type') === normalized;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-checked', active ? 'true' : 'false');
    });
  }

  function updateNutritionInputModePill() {
    const pill = document.getElementById('nutritionInputModePill');
    if (!pill) return;
    const hasPhoto = Boolean(state.nutrition.pendingPhoto);
    const hasText = Boolean(String((document.getElementById('nutritionTextInput') || {}).value || '').trim());

    if (hasPhoto && hasText) {
      pill.textContent = 'Photo + Text';
      pill.className = 'text-[10px] font-bold uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-500/40 text-emerald-600 dark:text-emerald-400 shrink-0';
    } else if (hasPhoto) {
      pill.textContent = 'Photo Only';
      pill.className = 'text-[10px] font-bold uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-amber-500/15 border border-amber-500/40 text-amber-700 dark:text-sandow-gold shrink-0';
    } else if (hasText) {
      pill.textContent = 'Text Only';
      pill.className = 'text-[10px] font-bold uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-sky-500/15 border border-sky-500/40 text-sky-600 dark:text-sky-400 shrink-0';
    } else {
      pill.textContent = 'Photo or Text';
      pill.className = 'text-[10px] font-semibold uppercase tracking-wider px-2 py-0.5 rounded-full bg-zinc-100 dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-800 text-zinc-500 dark:text-zinc-400 shrink-0';
    }
  }

  function clearPendingNutritionPhoto() {
    state.nutrition.pendingPhoto = null;
    const p1 = document.getElementById('nutritionPhotoInput');
    const p2 = document.getElementById('nutritionGalleryInput');
    if (p1) p1.value = '';
    if (p2) p2.value = '';
    const wrap = document.getElementById('nutritionPhotoPreviewWrap');
    if (wrap) wrap.classList.add('hidden');
    updateNutritionInputModePill();
  }

  async function handleNutritionPhotoSelected(file) {
    if (!file) return;
    const metaEl = document.getElementById('nutritionPhotoMeta');
    const wrap = document.getElementById('nutritionPhotoPreviewWrap');
    if (wrap) wrap.classList.remove('hidden');
    if (metaEl) metaEl.textContent = 'Compressing to <=1024px JPEG...';
    try {
      const compressed = await resizeImageToBase64(file, 1024, 0.8);
      state.nutrition.pendingPhoto = compressed;
      const img = document.getElementById('nutritionPhotoPreview');
      if (img) img.src = compressed.previewUrl;
      if (metaEl) {
        metaEl.textContent =
          compressed.width + '×' + compressed.height + ' JPEG · ~' + compressed.kb + ' KB';
      }
      updateNutritionInputModePill();
    } catch (err) {
      clearPendingNutritionPhoto();
      showToast('Photo error: ' + err.message, 'error');
    }
  }

  function filterCachedNutritionForDate(dateIso) {
    const bounds = getLocalDayBoundsIso(dateIso);
    const startMs = Date.parse(bounds.start_iso);
    const endMs = Date.parse(bounds.end_iso);
    return (state.nutritionLogs || [])
      .filter(function (row) {
        const tsMs = Date.parse(row.timestamp_iso || '');
        return !isNaN(tsMs) && tsMs >= startMs && tsMs <= endMs;
      })
      .sort(function (a, b) {
        return String(a.timestamp_iso || '').localeCompare(String(b.timestamp_iso || ''));
      });
  }

  function upsertGlobalNutritionCache(entry) {
    if (!entry || !entry.entry_id) return;
    const idx = state.nutritionLogs.findIndex(function (r) {
      return String(r.entry_id) === String(entry.entry_id);
    });
    if (idx === -1) {
      state.nutritionLogs.push(entry);
    } else {
      state.nutritionLogs[idx] = entry;
    }
  }

  function removeFromGlobalNutritionCache(entryId) {
    state.nutritionLogs = (state.nutritionLogs || []).filter(function (r) {
      return String(r.entry_id) !== String(entryId);
    });
  }

  async function loadNutritionForDate(dateIso, opts) {
    const options = opts || {};
    const targetDate = String(dateIso || getLocalDateIso()).slice(0, 10);
    state.nutrition.selectedDate = targetDate;
    state.nutrition.editingEntryId = null;
    state.nutrition.confirmDeleteId = null;

    const picker = document.getElementById('nutritionDatePicker');
    if (picker && picker.value !== targetDate) {
      picker.value = targetDate;
    }

    const todayBtn = document.getElementById('nutritionTodayBtn');
    if (todayBtn) {
      todayBtn.classList.toggle('hidden', targetDate === getLocalDateIso());
    }

    // Immediate optimistic render from cached 30d logs while syncing with Sheet
    state.nutrition.dateEntries = filterCachedNutritionForDate(targetDate);
    renderNutritionSummary();
    renderNutritionTable();
    updatePreviewTargetDateLabel();

    if (options.skipRemote) return;

    const loadingEl = document.getElementById('nutritionTableLoading');
    state.nutrition.loadingDate = true;
    if (loadingEl) loadingEl.classList.remove('hidden');

    try {
      const bounds = getLocalDayBoundsIso(targetDate);
      const resp = await rpc('getNutritionLogsByDate', {
        date_iso: targetDate,
        start_iso: bounds.start_iso,
        end_iso: bounds.end_iso,
      });
      // Discard stale response if user navigated to another date while request was in flight
      if (state.nutrition.selectedDate !== targetDate) return;

      const entries = Array.isArray(resp && resp.entries) ? resp.entries : [];
      state.nutrition.dateEntries = entries;
      const startMs = Date.parse(bounds.start_iso);
      const endMs = Date.parse(bounds.end_iso);
      state.nutritionLogs = (state.nutritionLogs || []).filter(function (r) {
        const tsMs = Date.parse(r.timestamp_iso || '');
        return isNaN(tsMs) || tsMs < startMs || tsMs > endMs;
      });
      entries.forEach(upsertGlobalNutritionCache);
      renderNutritionSummary();
      renderNutritionTable();
    } catch (err) {
      if (state.nutrition.selectedDate === targetDate) {
        showToast('Could not refresh meals for ' + targetDate + ': ' + err.message, 'error');
      }
    } finally {
      if (state.nutrition.selectedDate === targetDate) {
        state.nutrition.loadingDate = false;
        if (loadingEl) loadingEl.classList.add('hidden');
      }
    }
  }

  function updatePreviewTargetDateLabel() {
    const el = document.getElementById('previewTargetDateLabel');
    if (!el) return;
    const d = state.nutrition.selectedDate || getLocalDateIso();
    el.textContent =
      d === getLocalDateIso()
        ? 'Logging to Today (' + d + ')'
        : 'Logging to ' + formatNutritionDateLabel(d) + ' (' + d + ')';
  }

  function renderNutritionSummary() {
    const entries = state.nutrition.dateEntries || [];
    const targets = getActiveNutritionTargets();
    const dateIso = state.nutrition.selectedDate || getLocalDateIso();
    const dateLabel = formatNutritionDateLabel(dateIso);

    const totals = { cal: 0, pro: 0, carb: 0, fat: 0, fib: 0 };
    entries.forEach(function (entry) {
      totals.cal += Number(entry.calories || 0);
      totals.pro += Number(entry.protein_g || 0);
      totals.carb += Number(entry.carbs_g || 0);
      totals.fat += Number(entry.fat_g || 0);
      totals.fib += Number(entry.fiber_g || 0);
    });

    const headingEl = document.getElementById('nutritionSummaryHeading');
    if (headingEl) {
      headingEl.textContent = dateIso === getLocalDateIso() ? "Today's Macro Summary" : 'Macro Summary — ' + dateLabel;
    }

    const dayMealBadge = document.getElementById('nutritionDayMealCount');
    if (dayMealBadge) {
      dayMealBadge.textContent = entries.length + (entries.length === 1 ? ' meal' : ' meals');
    }

    // Calorie macro energy split
    const macroKcal = totals.pro * 4 + totals.carb * 4 + totals.fat * 9;
    const splitBadge = document.getElementById('nutritionCalorieSplitBadge');
    if (splitBadge) {
      if (macroKcal > 0) {
        const pPct = Math.round(((totals.pro * 4) / macroKcal) * 100);
        const cPct = Math.round(((totals.carb * 4) / macroKcal) * 100);
        const fPct = Math.max(0, 100 - pPct - cPct);
        splitBadge.textContent = 'Macro Split · P ' + pPct + '% · C ' + cPct + '% · F ' + fPct + '%';
      } else {
        splitBadge.textContent = 'P 0% · C 0% · F 0%';
      }
    }

    // Calories SVG Progress Ring
    const calTarget = Math.max(1, Number(targets.calories || 2400));
    const calRatio = totals.cal / calTarget;
    const calPct = Math.round(calRatio * 100);
    const calClamped = Math.max(0, Math.min(1, calRatio));
    const calRing = document.getElementById('calRingProgress');
    if (calRing) {
      calRing.style.strokeDasharray = CAL_RING_CIRCUMFERENCE.toFixed(2);
      calRing.style.strokeDashoffset = (CAL_RING_CIRCUMFERENCE * (1 - calClamped)).toFixed(2);
      calRing.style.stroke = calRatio > 1.12 ? '#ef4444' : calRatio >= 0.92 ? '#10b981' : '#f5c451';
    }
    const calPctEl = document.getElementById('macroCalPct');
    if (calPctEl) calPctEl.textContent = calPct + '%';
    const calTotalEl = document.getElementById('macroCalTotal');
    if (calTotalEl) calTotalEl.textContent = String(Math.round(totals.cal));
    const calTargetEl = document.getElementById('macroCalTargetLabel');
    if (calTargetEl) calTargetEl.textContent = '/ ' + Math.round(calTarget) + ' kcal';
    const calRemEl = document.getElementById('macroCalRemaining');
    if (calRemEl) {
      const diff = Math.round(calTarget - totals.cal);
      calRemEl.textContent =
        diff >= 0 ? diff + ' kcal remaining' : Math.abs(diff) + ' kcal over target';
      calRemEl.className =
        'text-[11px] font-medium ' +
        (diff < -150 ? 'text-red-500 dark:text-red-400' : 'text-zinc-500 dark:text-zinc-400');
    }

    // Helper for Protein / Carbs / Fat / Fiber mini-ring + horizontal bar
    const updateMacroCard = function (key, value, target) {
      const safeTarget = Math.max(1, Number(target || 1));
      const ratio = value / safeTarget;
      const pct = Math.round(ratio * 100);
      const clamped = Math.max(0, Math.min(1, ratio));

      const ring = document.getElementById('ring' + key);
      if (ring) {
        ring.style.strokeDasharray = MINI_RING_CIRCUMFERENCE.toFixed(2);
        ring.style.strokeDashoffset = (MINI_RING_CIRCUMFERENCE * (1 - clamped)).toFixed(2);
      }
      const pctEl = document.getElementById('pct' + key);
      if (pctEl) pctEl.textContent = Math.min(999, pct) + '%';

      const totalEl = document.getElementById('macro' + key + 'Total');
      if (totalEl) totalEl.textContent = Math.round(value) + 'g';

      const targetEl = document.getElementById('macro' + key + 'Target');
      if (targetEl) targetEl.textContent = '/ ' + Math.round(safeTarget) + 'g';

      const barEl = document.getElementById('bar' + key);
      if (barEl) barEl.style.width = Math.round(clamped * 100) + '%';

      const remEl = document.getElementById('rem' + key);
      if (remEl) {
        const left = Math.round(safeTarget - value);
        remEl.textContent = left >= 0 ? left + 'g left' : '+' + Math.abs(left) + 'g over';
      }
    };

    updateMacroCard('Protein', totals.pro, targets.protein_g);
    updateMacroCard('Carbs', totals.carb, targets.carbs_g);
    updateMacroCard('Fat', totals.fat, targets.fat_g);
    updateMacroCard('Fiber', totals.fib, targets.fiber_g);
  }

  function updatePreviewKcalSanityCheck() {
    const el = document.getElementById('previewMacroKcalCheck');
    const d = state.nutrition.draft;
    if (!el || !d) return;
    const calc = Math.round(d.protein_g * 4 + d.carbs_g * 4 + d.fat_g * 9);
    el.textContent = '4P + 4C + 9F ≈ ' + calc + ' kcal';
  }

  function syncPreviewTotalInputsFromDraft() {
    const d = state.nutrition.draft;
    if (!d) return;
    document.getElementById('previewTotalCalories').value = round1(d.total_calories);
    document.getElementById('previewTotalProtein').value = round1(d.protein_g);
    document.getElementById('previewTotalCarbs').value = round1(d.carbs_g);
    document.getElementById('previewTotalFat').value = round1(d.fat_g);
    document.getElementById('previewTotalFiber').value = round1(d.fiber_g);
    updatePreviewKcalSanityCheck();
  }

  function renderPreviewScaleChips() {
    const d = state.nutrition.draft;
    document.querySelectorAll('#previewScaleGroup .scale-chip').forEach(function (btn) {
      const factor = Number(btn.getAttribute('data-scale-factor'));
      btn.classList.toggle('active', Boolean(d && d.scaleFactor === factor));
    });
  }

  function renderPreviewItemsList() {
    const container = document.getElementById('previewItemsList');
    const d = state.nutrition.draft;
    if (!container || !d) return;

    const items = d.detected_items || [];
    if (items.length === 0) {
      container.innerHTML =
        '<div class="p-3 rounded-xl border border-dashed border-zinc-300 dark:border-zinc-700 text-xs text-zinc-500 text-center">' +
        'No individual items listed — edit the totals below directly or click <strong>+ Add Item</strong>.' +
        '</div>';
      return;
    }

    container.innerHTML = items
      .map(function (item, idx) {
        return (
          '<div class="p-2.5 rounded-xl bg-zinc-50 dark:bg-zinc-950 border border-zinc-200 dark:border-sandow-border space-y-2" data-item-index="' + idx + '">' +
          '<div class="grid grid-cols-12 gap-2 items-center">' +
          '<div class="col-span-6 sm:col-span-6">' +
          '<input type="text" data-item-field="name" value="' + escapeHtml(item.name) + '" placeholder="Food item" class="sandow-input text-xs font-semibold py-1.5" />' +
          '</div>' +
          '<div class="col-span-5 sm:col-span-5">' +
          '<input type="text" data-item-field="portion" value="' + escapeHtml(item.portion) + '" placeholder="Portion (e.g. 200g)" class="sandow-input text-xs py-1.5" />' +
          '</div>' +
          '<div class="col-span-1 flex justify-end">' +
          '<button type="button" data-remove-item="' + idx + '" class="w-7 h-7 rounded-lg text-zinc-400 hover:text-red-500 hover:bg-red-500/10 font-bold text-sm transition" title="Remove item" aria-label="Remove food item">&times;</button>' +
          '</div>' +
          '</div>' +
          '<div class="grid grid-cols-5 gap-1.5">' +
          '<div><label class="block text-[9px] uppercase text-zinc-500 mb-0.5">kcal</label><input type="number" min="0" step="1" data-item-field="calories" value="' + round1(item.calories) + '" class="sandow-input text-[11px] font-mono text-center py-1 px-1" /></div>' +
          '<div><label class="block text-[9px] uppercase text-emerald-500 mb-0.5">Pro g</label><input type="number" min="0" step="0.5" data-item-field="protein_g" value="' + round1(item.protein_g) + '" class="sandow-input text-[11px] font-mono text-center py-1 px-1" /></div>' +
          '<div><label class="block text-[9px] uppercase text-sky-400 mb-0.5">Carb g</label><input type="number" min="0" step="0.5" data-item-field="carbs_g" value="' + round1(item.carbs_g) + '" class="sandow-input text-[11px] font-mono text-center py-1 px-1" /></div>' +
          '<div><label class="block text-[9px] uppercase text-amber-400 mb-0.5">Fat g</label><input type="number" min="0" step="0.5" data-item-field="fat_g" value="' + round1(item.fat_g) + '" class="sandow-input text-[11px] font-mono text-center py-1 px-1" /></div>' +
          '<div><label class="block text-[9px] uppercase text-purple-400 mb-0.5">Fib g</label><input type="number" min="0" step="0.5" data-item-field="fiber_g" value="' + round1(item.fiber_g) + '" class="sandow-input text-[11px] font-mono text-center py-1 px-1" /></div>' +
          '</div>' +
          '</div>'
        );
      })
      .join('');
  }

  function renderNutritionPreview() {
    const idleEl = document.getElementById('nutritionPreviewIdle');
    const loadEl = document.getElementById('nutritionPreviewLoading');
    const cardEl = document.getElementById('nutritionPreviewCard');
    if (!idleEl || !loadEl || !cardEl) return;

    if (state.nutrition.estimating) {
      idleEl.classList.add('hidden');
      idleEl.classList.remove('lg:flex');
      cardEl.classList.add('hidden');
      loadEl.classList.remove('hidden');
      return;
    }

    loadEl.classList.add('hidden');
    const d = state.nutrition.draft;
    if (!d) {
      cardEl.classList.add('hidden');
      idleEl.classList.add('hidden', 'lg:flex');
      return;
    }

    idleEl.classList.add('hidden');
    idleEl.classList.remove('lg:flex');
    cardEl.classList.remove('hidden');

    document.getElementById('previewCardTitle').textContent = d.isManual
      ? 'Manual Meal Entry'
      : 'Confirm & Fine-Tune Estimate';

    // Confidence badge (High / Medium / Low)
    const confBadge = document.getElementById('previewConfidenceBadge');
    if (d.isManual) {
      confBadge.textContent = 'Manual Entry';
      confBadge.className = 'confidence-badge confidence-high';
    } else {
      const cm = getConfidenceMeta(d.confidence);
      confBadge.textContent = cm.label;
      confBadge.className = 'confidence-badge ' + cm.cls;
    }

    const modeBadge = document.getElementById('previewInputModeBadge');
    if (modeBadge) {
      modeBadge.textContent =
        d.has_photo && d.has_text ? 'Photo + Text' : d.has_photo ? 'Photo' : 'Text';
    }

    updatePreviewTargetDateLabel();

    // Attached photo thumbnail
    const thumbWrap = document.getElementById('previewPhotoThumbWrap');
    const thumbImg = document.getElementById('previewPhotoThumb');
    if (d.photo && d.photo.previewUrl) {
      thumbImg.src = d.photo.previewUrl;
      thumbWrap.classList.remove('hidden');
    } else {
      thumbWrap.classList.add('hidden');
    }

    document.getElementById('previewMealType').value =
      ['breakfast', 'lunch', 'dinner', 'snack'].indexOf(d.meal_type) !== -1 ? d.meal_type : 'lunch';
    document.getElementById('previewDescription').value = d.description || '';

    renderPreviewScaleChips();
    renderPreviewItemsList();
    syncPreviewTotalInputsFromDraft();

    // Assumptions list
    const assumpWrap = document.getElementById('previewAssumptionsWrap');
    const assumpList = document.getElementById('previewAssumptionsList');
    const assumptions = d.assumptions || [];
    if (assumptions.length > 0) {
      assumpWrap.classList.remove('hidden');
      assumpList.innerHTML = assumptions
        .map(function (a) { return '<li>' + escapeHtml(a) + '</li>'; })
        .join('');
    } else {
      assumpWrap.classList.add('hidden');
    }
  }

  function openManualNutritionDraft() {
    const mealType = state.nutrition.mealType || 'lunch';
    const typedText = String(document.getElementById('nutritionTextInput').value || '').trim();
    const photo = state.nutrition.pendingPhoto || null;
    const baseItems = [
      {
        name: typedText || 'Custom meal item',
        portion: '1 serving',
        calories: 0,
        protein_g: 0,
        carbs_g: 0,
        fat_g: 0,
        fiber_g: 0,
      },
    ];
    state.nutrition.draft = {
      isManual: true,
      meal_type: mealType,
      input_mode: photo ? 'photo' : 'text',
      has_photo: Boolean(photo),
      has_text: Boolean(typedText),
      description: typedText || '',
      confidence: 1.0,
      assumptions: [],
      detected_items: baseItems,
      total_calories: 0,
      protein_g: 0,
      carbs_g: 0,
      fat_g: 0,
      fiber_g: 0,
      baseSnapshot: {
        items: JSON.parse(JSON.stringify(baseItems)),
        totals: { total_calories: 0, protein_g: 0, carbs_g: 0, fat_g: 0, fiber_g: 0 },
      },
      scaleFactor: 1,
      user_edited: true,
      photo: photo,
    };
    renderNutritionPreview();
    const card = document.getElementById('nutritionPreviewCard');
    if (card) card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  function applyDraftScale(factor) {
    const d = state.nutrition.draft;
    if (!d || !d.baseSnapshot) return;
    const f = Number(factor || 1);
    d.scaleFactor = f;
    d.user_edited = f !== 1;
    d.detected_items = d.baseSnapshot.items.map(function (it) {
      return {
        name: it.name,
        portion: f === 1 ? it.portion : it.portion + ' (' + f + 'x)',
        calories: round1(it.calories * f),
        protein_g: round1(it.protein_g * f),
        carbs_g: round1(it.carbs_g * f),
        fat_g: round1(it.fat_g * f),
        fiber_g: round1(it.fiber_g * f),
      };
    });
    d.total_calories = round1(d.baseSnapshot.totals.total_calories * f);
    d.protein_g = round1(d.baseSnapshot.totals.protein_g * f);
    d.carbs_g = round1(d.baseSnapshot.totals.carbs_g * f);
    d.fat_g = round1(d.baseSnapshot.totals.fat_g * f);
    d.fiber_g = round1(d.baseSnapshot.totals.fiber_g * f);
    renderPreviewScaleChips();
    renderPreviewItemsList();
    syncPreviewTotalInputsFromDraft();
  }

  function sumDraftTotalsFromItems() {
    const d = state.nutrition.draft;
    if (!d) return;
    const sums = { total_calories: 0, protein_g: 0, carbs_g: 0, fat_g: 0, fiber_g: 0 };
    (d.detected_items || []).forEach(function (it) {
      sums.total_calories += Number(it.calories || 0);
      sums.protein_g += Number(it.protein_g || 0);
      sums.carbs_g += Number(it.carbs_g || 0);
      sums.fat_g += Number(it.fat_g || 0);
      sums.fiber_g += Number(it.fiber_g || 0);
    });
    d.total_calories = round1(sums.total_calories);
    d.protein_g = round1(sums.protein_g);
    d.carbs_g = round1(sums.carbs_g);
    d.fat_g = round1(sums.fat_g);
    d.fiber_g = round1(sums.fiber_g);
    d.scaleFactor = null;
    d.user_edited = true;
    renderPreviewScaleChips();
    syncPreviewTotalInputsFromDraft();
  }

  function renderNutritionTable() {
    const tbody = document.getElementById('nutritionTableBody');
    const tfoot = document.getElementById('nutritionTableFoot');
    const countBadge = document.getElementById('nutritionCountBadge');
    const dateLabelEl = document.getElementById('nutritionHistoryDateLabel');
    if (!tbody) return;

    const entries = state.nutrition.dateEntries || [];
    const dateIso = state.nutrition.selectedDate || getLocalDateIso();

    if (dateLabelEl) dateLabelEl.textContent = formatNutritionDateLabel(dateIso) + ' (' + dateIso + ')';
    if (countBadge) countBadge.textContent = entries.length + (entries.length === 1 ? ' entry' : ' entries');

    if (entries.length === 0) {
      tbody.innerHTML =
        '<tr><td colspan="8" class="py-8 text-center text-zinc-500">' +
        'No meals logged for ' + escapeHtml(formatNutritionDateLabel(dateIso)) + '. Use the input card above to estimate and log a meal.' +
        '</td></tr>';
      if (tfoot) tfoot.classList.add('hidden');
      return;
    }

    const totals = { cal: 0, pro: 0, carb: 0, fat: 0, fib: 0 };
    const rowsHtml = entries
      .map(function (entry) {
        const id = String(entry.entry_id || '');
        const cal = round1(entry.calories);
        const pro = round1(entry.protein_g);
        const carb = round1(entry.carbs_g);
        const fat = round1(entry.fat_g);
        const fib = round1(entry.fiber_g);
        totals.cal += cal;
        totals.pro += pro;
        totals.carb += carb;
        totals.fat += fat;
        totals.fib += fib;

        // Inline Edit Row
        if (state.nutrition.editingEntryId === id) {
          const mt = String(entry.meal_type || 'lunch').toLowerCase();
          const extraMealOpt =
            ['breakfast', 'lunch', 'dinner', 'snack'].indexOf(mt) === -1
              ? '<option value="' + escapeHtml(mt) + '" selected>' + escapeHtml(mt.replace(/_/g, ' ')) + '</option>'
              : '';
          return (
            '<tr class="bg-amber-500/5" data-edit-row="' + escapeHtml(id) + '">' +
            '<td colspan="8" class="p-3">' +
            '<form class="nutrition-inline-edit-form space-y-3" data-entry-id="' + escapeHtml(id) + '">' +
            '<div class="flex flex-wrap items-center justify-between gap-2">' +
            '<span class="text-[11px] font-bold uppercase tracking-wider text-amber-700 dark:text-sandow-gold">Editing Meal Entry</span>' +
            '<span class="text-[10px] font-mono text-zinc-500">' + escapeHtml(formatLocalTimeFromIso(entry.timestamp_iso)) + '</span>' +
            '</div>' +
            '<div class="grid grid-cols-1 sm:grid-cols-12 gap-2.5">' +
            '<div class="sm:col-span-3">' +
            '<label class="block text-[10px] text-zinc-500 mb-0.5">Meal Type</label>' +
            '<select name="meal_type" class="sandow-input text-xs py-1.5">' +
            '<option value="breakfast"' + (mt === 'breakfast' ? ' selected' : '') + '>Breakfast</option>' +
            '<option value="lunch"' + (mt === 'lunch' ? ' selected' : '') + '>Lunch</option>' +
            '<option value="dinner"' + (mt === 'dinner' ? ' selected' : '') + '>Dinner</option>' +
            '<option value="snack"' + (mt === 'snack' ? ' selected' : '') + '>Snack</option>' +
            extraMealOpt +
            '</select>' +
            '</div>' +
            '<div class="sm:col-span-9">' +
            '<label class="block text-[10px] text-zinc-500 mb-0.5">Description</label>' +
            '<input name="description" type="text" maxlength="200" value="' + escapeHtml(entry.description) + '" class="sandow-input text-xs py-1.5" required />' +
            '</div>' +
            '</div>' +
            '<div class="grid grid-cols-2 sm:grid-cols-5 gap-2">' +
            '<div><label class="block text-[10px] text-amber-600 dark:text-sandow-gold mb-0.5">Calories</label><input name="calories" type="number" min="0" step="0.5" value="' + cal + '" class="sandow-input text-xs font-mono py-1.5" required /></div>' +
            '<div><label class="block text-[10px] text-emerald-500 mb-0.5">Protein (g)</label><input name="protein_g" type="number" min="0" step="0.5" value="' + pro + '" class="sandow-input text-xs font-mono py-1.5" required /></div>' +
            '<div><label class="block text-[10px] text-sky-400 mb-0.5">Carbs (g)</label><input name="carbs_g" type="number" min="0" step="0.5" value="' + carb + '" class="sandow-input text-xs font-mono py-1.5" required /></div>' +
            '<div><label class="block text-[10px] text-amber-400 mb-0.5">Fat (g)</label><input name="fat_g" type="number" min="0" step="0.5" value="' + fat + '" class="sandow-input text-xs font-mono py-1.5" required /></div>' +
            '<div class="col-span-2 sm:col-span-1"><label class="block text-[10px] text-purple-400 mb-0.5">Fiber (g)</label><input name="fiber_g" type="number" min="0" step="0.5" value="' + fib + '" class="sandow-input text-xs font-mono py-1.5" required /></div>' +
            '</div>' +
            '<div class="flex items-center justify-end gap-2">' +
            '<button type="button" data-action="cancel-edit" class="px-3 py-1.5 rounded-lg border border-zinc-300 dark:border-zinc-700 text-xs font-semibold">Cancel</button>' +
            '<button type="submit" class="px-4 py-1.5 rounded-lg bg-sandow-gold hover:bg-amber-300 text-zinc-950 font-bold text-xs transition">Save Changes</button>' +
            '</div>' +
            '</form>' +
            '</td>' +
            '</tr>'
          );
        }

        // Standard Read Row
        const mt = String(entry.meal_type || 'lunch').toLowerCase();
        const tagCls =
          mt === 'breakfast'
            ? 'meal-tag-breakfast'
            : mt === 'lunch'
              ? 'meal-tag-lunch'
              : mt === 'dinner'
                ? 'meal-tag-dinner'
                : 'meal-tag-snack';

        const meta = safeJsonParse(entry.raw_ai_json, {});
        const items = Array.isArray(meta.detected_items) ? meta.detected_items : [];
        const assumptions = Array.isArray(meta.assumptions) ? meta.assumptions : [];
        const isExpanded = Boolean(state.nutrition.expandedEntryIds[id]);
        const conf = getConfidenceMeta(entry.confidence);
        const modeLabel =
          entry.input_mode === 'photo'
            ? (meta.has_text ? 'Photo+Text' : 'Photo')
            : 'Text';

        const actionsHtml =
          state.nutrition.confirmDeleteId === id
            ? '<div class="inline-flex items-center gap-1">' +
              '<button type="button" data-action="confirm-delete" data-entry-id="' + escapeHtml(id) + '" class="px-2 py-1 rounded-lg bg-red-600 hover:bg-red-500 text-white font-bold text-[11px] transition">Delete</button>' +
              '<button type="button" data-action="cancel-delete" class="px-2 py-1 rounded-lg border border-zinc-300 dark:border-zinc-700 text-[11px]">No</button>' +
              '</div>'
            : '<div class="inline-flex items-center gap-1">' +
              '<button type="button" data-action="start-edit" data-entry-id="' + escapeHtml(id) + '" class="px-2 py-1 rounded-lg border border-zinc-300 dark:border-zinc-700 hover:border-sandow-gold text-[11px] font-semibold transition">Edit</button>' +
              '<button type="button" data-action="ask-delete" data-entry-id="' + escapeHtml(id) + '" class="px-2 py-1 rounded-lg border border-zinc-300 dark:border-zinc-700 hover:border-red-400 hover:text-red-500 text-[11px] font-semibold transition">Delete</button>' +
              '</div>';

        let rowHtml =
          '<tr class="hover:bg-zinc-50/70 dark:hover:bg-zinc-900/50 transition">' +
          '<td class="py-3 pr-3 align-top whitespace-nowrap">' +
          '<span class="meal-tag ' + tagCls + '">' + escapeHtml(mt.replace(/_/g, ' ')) + '</span>' +
          '<div class="text-[10px] font-mono text-zinc-500 mt-1">' +
          escapeHtml(formatLocalTimeFromIso(entry.timestamp_iso)) + ' · ' + escapeHtml(modeLabel) +
          '</div>' +
          '</td>' +
          '<td class="py-3 pr-3 align-top max-w-xs">' +
          '<div class="font-medium text-xs sm:text-sm leading-snug">' + escapeHtml(entry.description) + '</div>' +
          '<div class="flex flex-wrap items-center gap-1.5 mt-1">' +
          '<span class="confidence-badge ' + conf.cls + '">' + escapeHtml(conf.shortLabel) + '</span>' +
          (meta.user_edited
            ? '<span class="text-[10px] px-1.5 py-0.5 rounded bg-zinc-200 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-300">Edited</span>'
            : '') +
          (items.length > 0
            ? '<button type="button" data-action="toggle-items" data-entry-id="' + escapeHtml(id) + '" class="text-[10px] font-semibold text-amber-600 dark:text-sandow-gold hover:underline">' +
              items.length + (items.length === 1 ? ' item ' : ' items ') + (isExpanded ? '&#9652;' : '&#9662;') +
              '</button>'
            : '') +
          '</div>' +
          '</td>' +
          '<td class="py-3 px-2 align-top text-right font-mono font-bold text-amber-600 dark:text-sandow-gold whitespace-nowrap">' + Math.round(cal) + '</td>' +
          '<td class="py-3 px-2 align-top text-right font-mono text-emerald-600 dark:text-emerald-400 whitespace-nowrap">' + pro + 'g</td>' +
          '<td class="py-3 px-2 align-top text-right font-mono text-sky-600 dark:text-sky-400 whitespace-nowrap">' + carb + 'g</td>' +
          '<td class="py-3 px-2 align-top text-right font-mono text-amber-600 dark:text-amber-400 whitespace-nowrap">' + fat + 'g</td>' +
          '<td class="py-3 px-2 align-top text-right font-mono text-purple-600 dark:text-purple-400 whitespace-nowrap">' + fib + 'g</td>' +
          '<td class="py-3 pl-3 align-top text-right whitespace-nowrap">' + actionsHtml + '</td>' +
          '</tr>';

        if (isExpanded && items.length > 0) {
          const breakdownRows = items
            .map(function (it) {
              return (
                '<div class="flex flex-wrap items-center justify-between gap-2 py-1 border-t border-zinc-200/60 dark:border-zinc-800/60 first:border-t-0">' +
                '<div class="text-[11px]"><span class="font-semibold">' + escapeHtml(it.name) + '</span> <span class="text-zinc-500">(' + escapeHtml(it.portion) + ')</span></div>' +
                '<div class="font-mono text-[10px] flex gap-2.5 text-zinc-600 dark:text-zinc-300">' +
                '<span>' + Math.round(Number(it.calories || 0)) + ' kcal</span>' +
                '<span class="text-emerald-500">P ' + round1(it.protein_g) + 'g</span>' +
                '<span class="text-sky-400">C ' + round1(it.carbs_g) + 'g</span>' +
                '<span class="text-amber-400">F ' + round1(it.fat_g) + 'g</span>' +
                '<span class="text-purple-400">Fib ' + round1(it.fiber_g) + 'g</span>' +
                '</div>' +
                '</div>'
              );
            })
            .join('');

          rowHtml +=
            '<tr class="bg-zinc-50/80 dark:bg-zinc-950/70">' +
            '<td colspan="8" class="px-4 py-2.5">' +
            '<div class="text-[10px] font-bold uppercase tracking-wider text-zinc-500 mb-1">Itemized Breakdown</div>' +
            breakdownRows +
            (assumptions.length
              ? '<div class="text-[10px] text-zinc-500 mt-1.5 pt-1 border-t border-zinc-200/60 dark:border-zinc-800/60 italic">Notes: ' +
                escapeHtml(assumptions.join(' · ')) + '</div>'
              : '') +
            '</td>' +
            '</tr>';
        }

        return rowHtml;
      })
      .join('');

    tbody.innerHTML = rowsHtml;

    if (tfoot) {
      tfoot.classList.remove('hidden');
      document.getElementById('tableFootCal').textContent = Math.round(totals.cal) + ' kcal';
      document.getElementById('tableFootPro').textContent = round1(totals.pro) + 'g';
      document.getElementById('tableFootCarb').textContent = round1(totals.carb) + 'g';
      document.getElementById('tableFootFat').textContent = round1(totals.fat) + 'g';
      document.getElementById('tableFootFib').textContent = round1(totals.fib) + 'g';
    }
  }

  function renderNutritionLogs() {
    if (!state.nutrition.selectedDate) {
      state.nutrition.selectedDate = getLocalDateIso();
    }
    const picker = document.getElementById('nutritionDatePicker');
    if (picker && !picker.value) {
      picker.value = state.nutrition.selectedDate;
    }
    state.nutrition.dateEntries = filterCachedNutritionForDate(state.nutrition.selectedDate);
    populateTargetsForm();
    renderNutritionSummary();
    renderNutritionTable();
    renderNutritionPreview();
    updateNutritionInputModePill();
  }

  /* ----------------------- Analytics Charts, Time-Range & Multi-Horizon AI Coach ----------------------- */
  const ANALYTICS_RANGE_DAYS = {
    '14d': 14,
    '30d': 30,
    '90d': 90,
    '1y': 365,
    all: Infinity,
  };

  const ANALYTICS_RANGE_LABELS = {
    '14d': 'Last 14 Days',
    '30d': 'Last 30 Days',
    '90d': 'Last 90 Days',
    '1y': 'Last 1 Year',
    all: 'All Time',
  };

  function computeEpley1RM(weightKg, reps) {
    const w = Number(weightKg || 0);
    const r = Number(reps || 0);
    if (w <= 0 || r <= 0) return 0;
    if (r === 1) return Math.round(w * 10) / 10;
    return Math.round(w * (1 + r / 30) * 10) / 10;
  }

  function getChartPalette() {
    const dark = document.documentElement.classList.contains('dark');
    return {
      tick: dark ? '#a1a1aa' : '#52525b',
      grid: dark ? '#27272a' : '#e4e4e7',
      legend: dark ? '#d4d4d8' : '#3f3f46',
      tooltipBg: dark ? '#18181b' : '#ffffff',
      tooltipBorder: dark ? '#3f3f46' : '#d4d4d8',
      tooltipTitle: dark ? '#f4f4f5' : '#18181b',
      tooltipBody: dark ? '#d4d4d8' : '#3f3f46',
    };
  }

  function getAnalyticsCutoffMs(rangeKey) {
    const days = ANALYTICS_RANGE_DAYS[rangeKey];
    if (!days || !isFinite(days)) return 0;
    return Date.now() - days * 24 * 60 * 60 * 1000;
  }

  function getIsoWeekMondayKey(dateObj) {
    const d = new Date(Date.UTC(dateObj.getUTCFullYear(), dateObj.getUTCMonth(), dateObj.getUTCDate()));
    const dayNum = d.getUTCDay() || 7; // Mon=1 .. Sun=7
    d.setUTCDate(d.getUTCDate() - (dayNum - 1));
    return d.toISOString().slice(0, 10);
  }

  function formatShortMonthDay(isoDate) {
    const parts = String(isoDate || '').slice(0, 10).split('-').map(Number);
    if (parts.length < 3 || !parts[0]) return String(isoDate || '');
    const dt = new Date(parts[0], (parts[1] || 1) - 1, parts[2] || 1);
    return dt.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  }

  function extractSandowPctFromMeasurement(row) {
    if (!row) return null;
    const obj = safeJsonParse(row.sandow_score_json, null);
    if (!obj || typeof obj !== 'object') return null;
    if (obj.harmony_score !== undefined && obj.harmony_score !== null && !isNaN(Number(obj.harmony_score))) {
      return Math.round(Number(obj.harmony_score) * 10) / 10;
    }
    if (Array.isArray(obj.comparison_table) && obj.comparison_table.length > 0) {
      const pcts = obj.comparison_table
        .map(function (r) { return Number(r.pct_of_ideal); })
        .filter(function (v) { return !isNaN(v) && v > 0; });
      if (pcts.length > 0) {
        const avg = pcts.reduce(function (a, b) { return a + b; }, 0) / pcts.length;
        return Math.round(avg * 10) / 10;
      }
    }
    return null;
  }

  function getFilteredAnalyticsData() {
    const range = state.analytics.range || '30d';
    const cutoffMs = getAnalyticsCutoffMs(range);

    const lifts = (state.liftLogs || []).filter(function (row) {
      if (!cutoffMs) return true;
      const ms = Date.parse(row.timestamp_iso || '');
      return !isNaN(ms) && ms >= cutoffMs;
    });

    const nutrition = (state.nutritionLogs || []).filter(function (row) {
      if (!cutoffMs) return true;
      const ms = Date.parse(row.timestamp_iso || '');
      return !isNaN(ms) && ms >= cutoffMs;
    });

    const allMeasSorted = (state.bodyMeasurements || [])
      .slice()
      .sort(function (a, b) {
        return String(a.date_iso || '').localeCompare(String(b.date_iso || ''));
      });

    const measInRange = allMeasSorted.filter(function (row) {
      if (!cutoffMs) return true;
      const dStr = String(row.date_iso || '').slice(0, 10);
      const ms = Date.parse(dStr ? dStr + 'T00:00:00.000Z' : '');
      return !isNaN(ms) && ms >= cutoffMs;
    });

    const showingAllMeasurementsFallback = measInRange.length < 2 && allMeasSorted.length >= 2;
    const measurements = showingAllMeasurementsFallback ? allMeasSorted : measInRange;

    return {
      range: range,
      lifts: lifts,
      nutrition: nutrition,
      measurements: measurements,
      allMeasurements: allMeasSorted,
      showingAllMeasurementsFallback: showingAllMeasurementsFallback,
    };
  }

  async function setAnalyticsRange(rangeKey) {
    const normalized = Object.prototype.hasOwnProperty.call(ANALYTICS_RANGE_DAYS, rangeKey)
      ? rangeKey
      : '30d';
    state.analytics.range = normalized;

    document.querySelectorAll('#analyticsRangeGroup .range-pill').forEach(function (btn) {
      btn.classList.toggle('active', btn.getAttribute('data-analytics-range') === normalized);
    });

    const neededDays = ANALYTICS_RANGE_DAYS[normalized];
    renderAnalyticsCharts();

    if (neededDays > state.analytics.loadedMaxDays) {
      const loader = document.getElementById('analyticsRangeLoading');
      state.analytics.loadingRange = true;
      if (loader) loader.classList.remove('hidden');
      try {
        const resp = await rpc('getAnalyticsDataset', normalized);
        if (resp) {
          if (Array.isArray(resp.lift_logs)) state.liftLogs = resp.lift_logs;
          if (Array.isArray(resp.nutrition_logs)) state.nutritionLogs = resp.nutrition_logs;
          if (Array.isArray(resp.body_measurements)) state.bodyMeasurements = resp.body_measurements;
          if (Array.isArray(resp.analytics_snapshots)) state.analyticsSnapshots = resp.analytics_snapshots;
          if (resp.rolling_10d_muscles) state.rolling10dMuscles = resp.rolling_10d_muscles;
          state.analytics.loadedMaxDays = Math.max(state.analytics.loadedMaxDays, neededDays);
        }
        renderAnalyticsPage();
      } catch (err) {
        showToast('Could not load ' + normalized.toUpperCase() + ' history: ' + err.message, 'error');
      } finally {
        state.analytics.loadingRange = false;
        if (loader) loader.classList.add('hidden');
      }
    }
  }

  function renderAnalyticsKpis(filtered) {
    // 1. Sessions & weekly consistency
    const sessionSet = {};
    let totalVol = 0;
    filtered.lifts.forEach(function (row) {
      const sid = String(row.session_id || '').trim() || String(row.timestamp_iso || '').slice(0, 10);
      if (sid) sessionSet[sid] = true;
      totalVol += Number(row.weight_kg || 0) * Number(row.reps || 0);
    });
    const sessionsCount = Object.keys(sessionSet).length;
    const rangeDays = ANALYTICS_RANGE_DAYS[filtered.range];
    let weeksSpan = isFinite(rangeDays) ? Math.max(1, rangeDays / 7) : 1;
    if (!isFinite(rangeDays) && filtered.lifts.length >= 2) {
      const times = filtered.lifts
        .map(function (r) { return Date.parse(r.timestamp_iso || ''); })
        .filter(function (v) { return !isNaN(v); })
        .sort(function (a, b) { return a - b; });
      if (times.length >= 2) {
        weeksSpan = Math.max(1, (times[times.length - 1] - times[0]) / (7 * 24 * 60 * 60 * 1000));
      }
    }
    const avgSessionsPerWk = Math.round((sessionsCount / weeksSpan) * 10) / 10;

    document.getElementById('kpiSessionsVal').textContent = String(sessionsCount);
    document.getElementById('kpiSessionsSub').textContent = avgSessionsPerWk + ' / week avg';

    // 2. Total volume
    document.getElementById('kpiVolumeVal').textContent = Math.round(totalVol).toLocaleString() + ' kg';
    document.getElementById('kpiVolumeSub').textContent = filtered.lifts.length + ' working sets';

    // 3. Avg daily nutrition
    const nutByDay = {};
    filtered.nutrition.forEach(function (row) {
      const d = String(row.timestamp_iso || '').slice(0, 10);
      if (!d) return;
      if (!nutByDay[d]) nutByDay[d] = { cal: 0, pro: 0 };
      nutByDay[d].cal += Number(row.calories || 0);
      nutByDay[d].pro += Number(row.protein_g || 0);
    });
    const nutDays = Object.keys(nutByDay);
    if (nutDays.length > 0) {
      let sumCal = 0;
      let sumPro = 0;
      nutDays.forEach(function (d) {
        sumCal += nutByDay[d].cal;
        sumPro += nutByDay[d].pro;
      });
      document.getElementById('kpiNutritionVal').textContent = Math.round(sumCal / nutDays.length) + ' kcal';
      document.getElementById('kpiNutritionSub').textContent =
        Math.round(sumPro / nutDays.length) + 'g protein · ' + nutDays.length + ' logged days';
    } else {
      document.getElementById('kpiNutritionVal').textContent = '-- kcal';
      document.getElementById('kpiNutritionSub').textContent = '0g protein · 0 logged days';
    }

    // 4. Sandow Harmony & latest weight delta
    const allMeas = filtered.allMeasurements || [];
    let latestSandow = null;
    for (let i = allMeas.length - 1; i >= 0; i--) {
      const pct = extractSandowPctFromMeasurement(allMeas[i]);
      if (pct !== null) {
        latestSandow = pct;
        break;
      }
    }
    if (latestSandow === null && state.profile && state.profile.sandow_report_json) {
      const rep = safeJsonParse(state.profile.sandow_report_json, null);
      if (rep && rep.harmony_score !== undefined && rep.harmony_score !== null) {
        latestSandow = Math.round(Number(rep.harmony_score) * 10) / 10;
      }
    }
    document.getElementById('kpiSandowVal').textContent = latestSandow !== null ? latestSandow + '%' : '--%';

    const weightedCheckins = allMeas.filter(function (m) {
      return m.weight_kg !== '' && m.weight_kg !== null && m.weight_kg !== undefined && !isNaN(Number(m.weight_kg));
    });
    if (weightedCheckins.length >= 2) {
      const firstW = Number(weightedCheckins[0].weight_kg);
      const lastW = Number(weightedCheckins[weightedCheckins.length - 1].weight_kg);
      const delta = Math.round((lastW - firstW) * 10) / 10;
      document.getElementById('kpiSandowSub').textContent =
        lastW + ' kg (' + (delta >= 0 ? '+' : '') + delta + ' kg · ' + allMeas.length + ' check-ins)';
    } else if (weightedCheckins.length === 1) {
      document.getElementById('kpiSandowSub').textContent =
        Number(weightedCheckins[0].weight_kg) + ' kg · 1 check-in';
    } else {
      document.getElementById('kpiSandowSub').textContent = 'No check-ins yet';
    }
  }

  function renderStrengthProgressionChart(lifts) {
    const select = document.getElementById('analyticsExerciseSelect');
    const badge = document.getElementById('strengthTrendBadge');
    const emptyEl = document.getElementById('strengthChartEmpty');
    const canvas = document.getElementById('strengthProgressionChart');
    if (!select || !canvas || typeof Chart === 'undefined') return;

    // Count sets per exercise to populate dropdown (most frequent first)
    const exCounts = {};
    lifts.forEach(function (row) {
      const name = String(row.exercise_name || '').trim();
      if (name && Number(row.weight_kg || 0) > 0 && Number(row.reps || 0) > 0) {
        exCounts[name] = (exCounts[name] || 0) + 1;
      }
    });

    const exerciseNames = Object.keys(exCounts).sort(function (a, b) {
      return exCounts[b] - exCounts[a] || a.localeCompare(b);
    });

    if (exerciseNames.length === 0) {
      select.innerHTML = '<option value="">-- No weighted lifts in range --</option>';
      state.analytics.selectedExercise = '';
    } else {
      if (!state.analytics.selectedExercise || exerciseNames.indexOf(state.analytics.selectedExercise) === -1) {
        state.analytics.selectedExercise = exerciseNames[0];
      }
      select.innerHTML = exerciseNames
        .map(function (name) {
          const sel = name === state.analytics.selectedExercise ? ' selected' : '';
          return '<option value="' + escapeHtml(name) + '"' + sel + '>' + escapeHtml(name) + ' (' + exCounts[name] + ' sets)</option>';
        })
        .join('');
    }

    const chosen = state.analytics.selectedExercise;
    const byDay = {};
    if (chosen) {
      lifts.forEach(function (row) {
        if (String(row.exercise_name || '').trim() !== chosen) return;
        const w = Number(row.weight_kg || 0);
        const r = Number(row.reps || 0);
        if (w <= 0 || r <= 0) return;
        const day = String(row.timestamp_iso || '').slice(0, 10);
        if (!day) return;
        const e1rm = computeEpley1RM(w, r);
        if (!byDay[day]) {
          byDay[day] = { e1rm: e1rm, maxWeight: w, bestSet: w + ' kg × ' + r };
        } else {
          if (e1rm > byDay[day].e1rm) {
            byDay[day].e1rm = e1rm;
            byDay[day].bestSet = w + ' kg × ' + r;
          }
          if (w > byDay[day].maxWeight) {
            byDay[day].maxWeight = w;
          }
        }
      });
    }

    const days = Object.keys(byDay).sort();
    if (state.charts.strengthProgression) {
      state.charts.strengthProgression.destroy();
      state.charts.strengthProgression = null;
    }

    if (days.length === 0) {
      emptyEl.classList.remove('hidden');
      badge.textContent = '--';
      return;
    }

    emptyEl.classList.add('hidden');
    const e1rmSeries = days.map(function (d) { return byDay[d].e1rm; });
    const maxWSeries = days.map(function (d) { return byDay[d].maxWeight; });
    const latestVal = e1rmSeries[e1rmSeries.length - 1];
    const deltaVal = Math.round((latestVal - e1rmSeries[0]) * 10) / 10;
    badge.textContent =
      'e1RM ' + latestVal + ' kg' + (days.length >= 2 ? ' (' + (deltaVal >= 0 ? '+' : '') + deltaVal + ' kg)' : '');

    const pal = getChartPalette();
    state.charts.strengthProgression = new Chart(canvas, {
      type: 'line',
      data: {
        labels: days.map(formatShortMonthDay),
        datasets: [
          {
            label: 'Est. 1RM (kg)',
            data: e1rmSeries,
            borderColor: '#f5c451',
            backgroundColor: 'rgba(245, 196, 81, 0.14)',
            borderWidth: 2.5,
            pointRadius: 4,
            pointHoverRadius: 6,
            tension: 0.25,
            fill: true,
          },
          {
            label: 'Max Weight (kg)',
            data: maxWSeries,
            borderColor: '#38bdf8',
            backgroundColor: 'rgba(56, 189, 248, 0.08)',
            borderWidth: 2,
            borderDash: [5, 4],
            pointRadius: 3.5,
            pointHoverRadius: 5.5,
            tension: 0.25,
            fill: false,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { labels: { color: pal.legend, boxWidth: 12, font: { size: 11 } } },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipTitle,
            bodyColor: pal.tooltipBody,
            callbacks: {
              afterBody: function (items) {
                if (!items || !items.length) return '';
                const dayKey = days[items[0].dataIndex];
                const info = byDay[dayKey];
                return info ? 'Best set: ' + info.bestSet : '';
              },
            },
          },
        },
        scales: {
          x: { ticks: { color: pal.tick, font: { size: 10 } }, grid: { display: false } },
          y: {
            ticks: {
              color: pal.tick,
              font: { size: 10 },
              callback: function (v) { return v + ' kg'; },
            },
            grid: { color: pal.grid },
          },
        },
      },
    });
  }

  function renderVolumeConsistencyChart(lifts) {
    const canvas = document.getElementById('volumeConsistencyChart');
    const emptyEl = document.getElementById('volumeChartEmpty');
    const badge = document.getElementById('volumeConsistencyBadge');
    if (!canvas || typeof Chart === 'undefined') return;

    const byWeek = {};
    lifts.forEach(function (row) {
      const ms = Date.parse(row.timestamp_iso || '');
      if (isNaN(ms)) return;
      const wkKey = getIsoWeekMondayKey(new Date(ms));
      if (!byWeek[wkKey]) {
        byWeek[wkKey] = { volume: 0, sessions: {} };
      }
      byWeek[wkKey].volume += Number(row.weight_kg || 0) * Number(row.reps || 0);
      const sid = String(row.session_id || '').trim() || String(row.timestamp_iso || '').slice(0, 10);
      if (sid) byWeek[wkKey].sessions[sid] = true;
    });

    const weeks = Object.keys(byWeek).sort();
    if (state.charts.volumeConsistency) {
      state.charts.volumeConsistency.destroy();
      state.charts.volumeConsistency = null;
    }

    if (weeks.length === 0) {
      emptyEl.classList.remove('hidden');
      badge.textContent = '0 wks';
      return;
    }

    emptyEl.classList.add('hidden');
    const volSeries = weeks.map(function (w) { return Math.round(byWeek[w].volume); });
    const sessSeries = weeks.map(function (w) { return Object.keys(byWeek[w].sessions).length; });
    const avgVol = Math.round(volSeries.reduce(function (a, b) { return a + b; }, 0) / weeks.length);
    badge.textContent = weeks.length + ' wks · avg ' + avgVol.toLocaleString() + ' kg/wk';

    const pal = getChartPalette();
    state.charts.volumeConsistency = new Chart(canvas, {
      type: 'bar',
      data: {
        labels: weeks.map(function (w) { return 'Wk ' + formatShortMonthDay(w); }),
        datasets: [
          {
            label: 'Weekly Volume (kg)',
            data: volSeries,
            yAxisID: 'yVolume',
            backgroundColor: 'rgba(245, 196, 81, 0.85)',
            borderColor: '#f5c451',
            borderWidth: 1,
            borderRadius: 6,
          },
          {
            label: 'Sessions Completed',
            data: sessSeries,
            yAxisID: 'ySessions',
            backgroundColor: 'rgba(16, 185, 129, 0.85)',
            borderColor: '#10b981',
            borderWidth: 1,
            borderRadius: 6,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { labels: { color: pal.legend, boxWidth: 12, font: { size: 11 } } },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipTitle,
            bodyColor: pal.tooltipBody,
          },
        },
        scales: {
          x: { ticks: { color: pal.tick, font: { size: 10 } }, grid: { display: false } },
          yVolume: {
            type: 'linear',
            position: 'left',
            beginAtZero: true,
            ticks: {
              color: pal.tick,
              font: { size: 10 },
              callback: function (v) { return v >= 1000 ? (v / 1000).toFixed(1) + 'k' : v; },
            },
            grid: { color: pal.grid },
          },
          ySessions: {
            type: 'linear',
            position: 'right',
            beginAtZero: true,
            suggestedMax: 7,
            ticks: { color: '#10b981', stepSize: 1, precision: 0, font: { size: 10 } },
            grid: { drawOnChartArea: false },
          },
        },
      },
    });
  }

  function renderNutritionAdherenceChart(nutritionLogs, rangeKey) {
    const canvas = document.getElementById('nutritionAdherenceChart');
    const emptyEl = document.getElementById('nutritionChartEmpty');
    const badge = document.getElementById('nutritionAdherenceBadge');
    const winBadge = document.getElementById('nutritionChartWindowBadge');
    if (!canvas || typeof Chart === 'undefined') return;

    if (winBadge) winBadge.textContent = ANALYTICS_RANGE_LABELS[rangeKey] || 'Last 30 Days';

    const daily = {};
    nutritionLogs.forEach(function (row) {
      const day = String(row.timestamp_iso || '').slice(0, 10);
      if (!day) return;
      if (!daily[day]) daily[day] = { cal: 0, pro: 0 };
      daily[day].cal += Number(row.calories || 0);
      daily[day].pro += Number(row.protein_g || 0);
    });

    const days = Object.keys(daily).sort();
    if (state.charts.nutritionAdherence) {
      state.charts.nutritionAdherence.destroy();
      state.charts.nutritionAdherence = null;
    }

    if (days.length === 0) {
      emptyEl.classList.remove('hidden');
      badge.textContent = '--';
      return;
    }

    emptyEl.classList.add('hidden');
    const calSeries = days.map(function (d) { return Math.round(daily[d].cal); });
    const proSeries = days.map(function (d) { return Math.round(daily[d].pro); });
    const avgCal = Math.round(calSeries.reduce(function (a, b) { return a + b; }, 0) / days.length);
    const avgPro = Math.round(proSeries.reduce(function (a, b) { return a + b; }, 0) / days.length);
    badge.textContent = 'Avg ' + avgCal.toLocaleString() + ' kcal · ' + avgPro + 'g P';

    const targets = getActiveNutritionTargets();
    const targetCalSeries = days.map(function () { return Math.round(targets.calories); });

    const pal = getChartPalette();
    state.charts.nutritionAdherence = new Chart(canvas, {
      type: 'line',
      data: {
        labels: days.map(formatShortMonthDay),
        datasets: [
          {
            label: 'Calories (kcal)',
            data: calSeries,
            yAxisID: 'yCal',
            borderColor: '#f5c451',
            backgroundColor: 'rgba(245, 196, 81, 0.14)',
            borderWidth: 2.2,
            pointRadius: days.length > 35 ? 1.5 : 3.5,
            tension: 0.25,
            fill: true,
          },
          {
            label: 'Calorie Target',
            data: targetCalSeries,
            yAxisID: 'yCal',
            borderColor: 'rgba(245, 196, 81, 0.45)',
            borderDash: [4, 4],
            borderWidth: 1.5,
            pointRadius: 0,
            fill: false,
          },
          {
            label: 'Protein (g)',
            data: proSeries,
            yAxisID: 'yPro',
            borderColor: '#10b981',
            backgroundColor: 'rgba(16, 185, 129, 0.1)',
            borderWidth: 2.2,
            pointRadius: days.length > 35 ? 1.5 : 3.5,
            tension: 0.25,
            fill: false,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { labels: { color: pal.legend, boxWidth: 12, font: { size: 11 } } },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipTitle,
            bodyColor: pal.tooltipBody,
          },
        },
        scales: {
          x: { ticks: { color: pal.tick, maxTicksLimit: 10, font: { size: 10 } }, grid: { display: false } },
          yCal: {
            type: 'linear',
            position: 'left',
            beginAtZero: true,
            ticks: { color: pal.tick, font: { size: 10 } },
            grid: { color: pal.grid },
          },
          yPro: {
            type: 'linear',
            position: 'right',
            beginAtZero: true,
            ticks: {
              color: '#10b981',
              font: { size: 10 },
              callback: function (v) { return v + 'g'; },
            },
            grid: { drawOnChartArea: false },
          },
        },
      },
    });
  }

  function renderBodyMeasurementsChart(measurements, fallbackAll) {
    const canvas = document.getElementById('bodyMeasurementsChart');
    const emptyEl = document.getElementById('measurementsChartEmpty');
    const badge = document.getElementById('bodyMeasurementsBadge');
    if (!canvas || typeof Chart === 'undefined') return;

    if (state.charts.bodyMeasurements) {
      state.charts.bodyMeasurements.destroy();
      state.charts.bodyMeasurements = null;
    }

    if (!measurements || measurements.length === 0) {
      emptyEl.classList.remove('hidden');
      badge.textContent = '0 check-ins';
      return;
    }

    emptyEl.classList.add('hidden');
    badge.textContent =
      (fallbackAll ? 'All ' : '') +
      measurements.length +
      (measurements.length === 1 ? ' check-in' : ' check-ins');

    const labels = measurements.map(function (r) {
      return formatShortMonthDay(r.date_iso);
    });
    const toNumOrNull = function (v) {
      if (v === '' || v === null || v === undefined) return null;
      const n = Number(v);
      return isNaN(n) ? null : n;
    };

    const vis = state.analytics.visibleMeasurementSeries;
    const datasets = [];
    if (vis.weight_kg) {
      datasets.push({
        label: 'Weight (kg)',
        data: measurements.map(function (r) { return toNumOrNull(r.weight_kg); }),
        yAxisID: 'yMeasure',
        borderColor: '#f5c451',
        backgroundColor: '#f5c451',
        borderWidth: 2.2,
        pointRadius: 4,
        spanGaps: true,
        tension: 0.25,
      });
    }
    if (vis.waist_cm) {
      datasets.push({
        label: 'Waist (cm)',
        data: measurements.map(function (r) { return toNumOrNull(r.waist_cm); }),
        yAxisID: 'yMeasure',
        borderColor: '#f43f5e',
        backgroundColor: '#f43f5e',
        borderWidth: 2,
        pointRadius: 3.5,
        spanGaps: true,
        tension: 0.25,
      });
    }
    if (vis.chest_cm) {
      datasets.push({
        label: 'Chest (cm)',
        data: measurements.map(function (r) { return toNumOrNull(r.chest_cm); }),
        yAxisID: 'yMeasure',
        borderColor: '#38bdf8',
        backgroundColor: '#38bdf8',
        borderWidth: 2,
        pointRadius: 3.5,
        spanGaps: true,
        tension: 0.25,
      });
    }
    if (vis.bicep_cm) {
      datasets.push({
        label: 'Arms (cm)',
        data: measurements.map(function (r) { return toNumOrNull(r.bicep_cm); }),
        yAxisID: 'yMeasure',
        borderColor: '#a855f7',
        backgroundColor: '#a855f7',
        borderWidth: 2,
        pointRadius: 3.5,
        spanGaps: true,
        tension: 0.25,
      });
    }
    if (vis.sandow_pct) {
      datasets.push({
        label: 'Sandow % Ideal',
        data: measurements.map(extractSandowPctFromMeasurement),
        yAxisID: 'ySandow',
        borderColor: '#10b981',
        backgroundColor: '#10b981',
        borderDash: [5, 3],
        borderWidth: 2.4,
        pointRadius: 4,
        spanGaps: true,
        tension: 0.25,
      });
    }

    const pal = getChartPalette();
    state.charts.bodyMeasurements = new Chart(canvas, {
      type: 'line',
      data: { labels: labels, datasets: datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { labels: { color: pal.legend, boxWidth: 10, font: { size: 10 } } },
          tooltip: {
            backgroundColor: pal.tooltipBg,
            borderColor: pal.tooltipBorder,
            borderWidth: 1,
            titleColor: pal.tooltipTitle,
            bodyColor: pal.tooltipBody,
          },
        },
        scales: {
          x: { ticks: { color: pal.tick, font: { size: 10 } }, grid: { display: false } },
          yMeasure: {
            type: 'linear',
            position: 'left',
            ticks: { color: pal.tick, font: { size: 10 } },
            grid: { color: pal.grid },
          },
          ySandow: {
            type: 'linear',
            position: 'right',
            min: 0,
            max: 100,
            ticks: {
              color: '#10b981',
              font: { size: 10 },
              callback: function (v) { return v + '%'; },
            },
            grid: { drawOnChartArea: false },
          },
        },
      },
    });
  }

  function renderAnalyticsMusclePills() {
    const wrap = document.getElementById('analyticsMuscleSummaryPills');
    if (!wrap) return;
    const rolling = state.rolling10dMuscles || computeLocalRolling10d_();
    const muscles = rolling.muscles || {};
    const ranked = Object.keys(muscles)
      .map(function (m) { return muscles[m]; })
      .filter(function (item) { return item.effective_sets > 0; })
      .sort(function (a, b) { return b.effective_sets - a.effective_sets; });

    if (!ranked.length) {
      wrap.innerHTML = '<span class="text-zinc-500">No sets recorded in the last 10 days yet.</span>';
      return;
    }

    wrap.innerHTML = ranked
      .slice(0, 8)
      .map(function (item) {
        return (
          '<span class="px-2 py-0.5 rounded-full bg-zinc-100 dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-800 font-mono">' +
          escapeHtml(MUSCLE_LABELS[item.muscle] || item.muscle) + ': <strong>' + item.effective_sets + '</strong>' +
          '</span>'
        );
      })
      .join('');
  }

  function renderAnalyticsCharts() {
    const filtered = getFilteredAnalyticsData();
    renderAnalyticsKpis(filtered);
    renderStrengthProgressionChart(filtered.lifts);
    renderVolumeConsistencyChart(filtered.lifts);
    renderNutritionAdherenceChart(filtered.nutrition, filtered.range);
    renderBodyMeasurementsChart(filtered.measurements, filtered.showingAllMeasurementsFallback);
    renderRollingMannequin('analytics', state.rolling10dMuscles);
    renderAnalyticsMusclePills();
  }

  /* ----------------------- Multi-Horizon AI Assessment & Saved Snapshots ----------------------- */
  function formatHorizonStatus(statusStr) {
    const key = String(statusStr || 'on_track').trim().toLowerCase();
    const map = {
      on_track: { label: 'On Track', cls: 'horizon-status-on_track' },
      needs_adjustment: { label: 'Needs Adjustment', cls: 'horizon-status-needs_adjustment' },
      plateau_risk: { label: 'Plateau Risk', cls: 'horizon-status-plateau_risk' },
      insufficient_data: { label: 'Insufficient Data', cls: 'horizon-status-insufficient_data' },
    };
    return map[key] || { label: key.replace(/_/g, ' '), cls: 'horizon-status-on_track' };
  }

  function extractAssessmentFromSnapshot(snapshot) {
    if (!snapshot) return null;
    const metricsObj = safeJsonParse(snapshot.metrics_json, {});
    const savedAssessment = metricsObj && metricsObj.assessment && typeof metricsObj.assessment === 'object'
      ? metricsObj.assessment
      : null;
    const recs = safeJsonParse(snapshot.recommendations_json, []);

    if (savedAssessment) {
      return {
        snapshot_id: snapshot.snapshot_id || savedAssessment.snapshot_id,
        generated_at: snapshot.generated_at || savedAssessment.generated_at,
        current_goal: savedAssessment.current_goal || (state.profile && state.profile.goal) || '',
        short_term: savedAssessment.short_term || null,
        mid_term: savedAssessment.mid_term || null,
        long_term: savedAssessment.long_term || null,
        key_trends: Array.isArray(savedAssessment.key_trends) ? savedAssessment.key_trends : [],
        plateau_warnings: Array.isArray(savedAssessment.plateau_warnings) ? savedAssessment.plateau_warnings : [],
        next_week_adjustments: Array.isArray(savedAssessment.next_week_adjustments) ? savedAssessment.next_week_adjustments : [],
        action_items: Array.isArray(savedAssessment.action_items) && savedAssessment.action_items.length
          ? savedAssessment.action_items
          : recs,
      };
    }

    // Backwards-compatible fallback for older single-horizon AnalyticsSnapshots rows
    const fallbackHorizon = snapshot.horizon || 'short_term';
    const fallbackCard = {
      status: 'on_track',
      summary_md: snapshot.summary_md || 'Coaching snapshot saved.',
      highlights: [],
    };
    const emptyCard = {
      status: 'insufficient_data',
      summary_md: 'Generate a fresh AI Progress Assessment to populate all three horizons together.',
      highlights: [],
    };
    return {
      snapshot_id: snapshot.snapshot_id,
      generated_at: snapshot.generated_at,
      current_goal: (metricsObj && metricsObj.current_goal) || (state.profile && state.profile.goal) || '',
      short_term: fallbackHorizon === 'short_term' ? fallbackCard : emptyCard,
      mid_term: fallbackHorizon === 'mid_term' ? fallbackCard : emptyCard,
      long_term: fallbackHorizon === 'long_term' ? fallbackCard : emptyCard,
      key_trends: [],
      plateau_warnings: [],
      next_week_adjustments: [],
      action_items: recs,
    };
  }

  function applyAnalyticsHorizonView() {
    const view = state.analytics.horizonView || 'all';
    const grid = document.getElementById('analyticsHorizonGrid');
    if (!grid) return;

    document.querySelectorAll('#analyticsHorizonTabs .horizon-tab').forEach(function (btn) {
      btn.classList.toggle('active', btn.getAttribute('data-horizon-view') === view);
    });

    const isAll = view === 'all';
    grid.className = isAll
      ? 'grid grid-cols-1 lg:grid-cols-3 gap-4'
      : 'grid grid-cols-1 gap-4';

    ['short_term', 'mid_term', 'long_term'].forEach(function (h) {
      const card = document.getElementById('horizonCard-' + h);
      if (card) {
        card.classList.toggle('hidden', !isAll && view !== h);
      }
    });
  }

  function renderSnapshotSelector() {
    const select = document.getElementById('analyticsSnapshotSelect');
    const countBadge = document.getElementById('analyticsSnapshotCountBadge');
    const snaps = (state.analyticsSnapshots || []).slice().sort(function (a, b) {
      return String(b.generated_at || '').localeCompare(String(a.generated_at || ''));
    });

    if (countBadge) {
      countBadge.textContent = snaps.length + ' saved';
    }
    if (!select) return;

    if (snaps.length === 0) {
      select.innerHTML = '<option value="">No saved snapshots yet</option>';
      state.analytics.selectedSnapshotId = null;
      return;
    }

    const hasSelected = snaps.some(function (s) {
      return String(s.snapshot_id) === String(state.analytics.selectedSnapshotId);
    });
    if (!hasSelected) {
      state.analytics.selectedSnapshotId = snaps[0].snapshot_id;
    }

    select.innerHTML = snaps
      .map(function (s, idx) {
        const ts = String(s.generated_at || '').slice(0, 16).replace('T', ' ');
        const label = (idx === 0 ? 'Latest · ' : '') + (ts || 'Saved snapshot');
        const sel = String(s.snapshot_id) === String(state.analytics.selectedSnapshotId) ? ' selected' : '';
        return '<option value="' + escapeHtml(s.snapshot_id) + '"' + sel + '>' + escapeHtml(label) + '</option>';
      })
      .join('');
  }

  function renderAnalyticsSnapshot(snapshot) {
    const emptyEl = document.getElementById('analyticsAssessEmpty');
    const contentEl = document.getElementById('analyticsAssessContent');
    const loadEl = document.getElementById('analyticsAssessLoading');

    if (loadEl) loadEl.classList.toggle('hidden', !state.analytics.generating);

    if (!snapshot) {
      if (emptyEl) emptyEl.classList.toggle('hidden', state.analytics.generating);
      if (contentEl) contentEl.classList.add('hidden');
      return;
    }

    if (emptyEl) emptyEl.classList.add('hidden');
    if (contentEl) contentEl.classList.remove('hidden');

    state.analytics.selectedSnapshotId = snapshot.snapshot_id;
    renderSnapshotSelector();

    const data = extractAssessmentFromSnapshot(snapshot);
    if (!data) return;

    const genAt = data.generated_at ? String(data.generated_at).slice(0, 19).replace('T', ' ') + ' UTC' : '—';
    document.getElementById('analyticsGeneratedAt').textContent = genAt;

    const goalBadge = document.getElementById('analyticsSnapshotGoalBadge');
    if (goalBadge) {
      goalBadge.textContent = data.current_goal ? 'Goal: ' + String(data.current_goal).replace(/_/g, ' ') : '';
    }

    const noticeEl = document.getElementById('analyticsSnapshotNotice');
    if (noticeEl) {
      const isFresh =
        state.analytics.justGeneratedId &&
        String(state.analytics.justGeneratedId) === String(data.snapshot_id);
      noticeEl.textContent = isFresh ? 'Freshly Generated & Saved' : 'Loaded from AnalyticsSnapshots (Cached)';
    }

    // Render each of the 3 horizon cards
    ['short_term', 'mid_term', 'long_term'].forEach(function (hKey) {
      const hObj = data[hKey] || {
        status: 'insufficient_data',
        summary_md: 'No assessment narrative recorded for this horizon.',
        highlights: [],
      };
      const st = formatHorizonStatus(hObj.status);
      const statusEl = document.getElementById('status-' + hKey);
      if (statusEl) {
        statusEl.textContent = st.label;
        statusEl.className = 'horizon-status-pill ' + st.cls;
      }
      const sumEl = document.getElementById('summary-' + hKey);
      if (sumEl) {
        sumEl.textContent = hObj.summary_md || '';
      }
      const hlEl = document.getElementById('highlights-' + hKey);
      if (hlEl) {
        const highlights = Array.isArray(hObj.highlights) ? hObj.highlights : [];
        if (highlights.length === 0) {
          hlEl.classList.add('hidden');
          hlEl.innerHTML = '';
        } else {
          hlEl.classList.remove('hidden');
          hlEl.innerHTML = highlights
            .map(function (item) {
              return '<li class="flex items-start gap-1.5"><span class="text-amber-500 dark:text-sandow-gold font-bold">&#8226;</span><span>' + escapeHtml(item) + '</span></li>';
            })
            .join('');
        }
      }
    });

    applyAnalyticsHorizonView();

    const fillList = function (elId, items, emptyMsg) {
      const ul = document.getElementById(elId);
      if (!ul) return;
      if (!items || !items.length) {
        ul.innerHTML = '<li class="list-none -ml-4 text-zinc-500 italic">' + escapeHtml(emptyMsg) + '</li>';
      } else {
        ul.innerHTML = items.map(function (t) { return '<li>' + escapeHtml(t) + '</li>'; }).join('');
      }
    };

    fillList('analyticsKeyTrendsList', data.key_trends, 'No specific trends flagged.');
    fillList('analyticsPlateauWarningsList', data.plateau_warnings, 'No plateaus detected.');
    fillList('analyticsNextWeekList', data.next_week_adjustments, 'Keep current plan steady.');

    const recs = data.action_items || [];
    const recList = document.getElementById('analyticsRecommendationsList');
    if (!recs.length) {
      recList.innerHTML = '<p class="text-zinc-500 col-span-full">No specific action items returned.</p>';
    } else {
      recList.innerHTML = recs
        .map(function (r) {
          const prio = String(r.priority || 'medium').toLowerCase();
          const prioCls =
            prio === 'high'
              ? 'bg-red-500/15 text-red-500 border-red-500/30'
              : prio === 'low'
                ? 'bg-zinc-200 dark:bg-zinc-800 text-zinc-600 dark:text-zinc-300 border-zinc-300 dark:border-zinc-700'
                : 'bg-amber-500/15 text-amber-700 dark:text-sandow-gold border-amber-500/30';
          return (
            '<div class="p-3.5 rounded-xl bg-zinc-50 dark:bg-zinc-950 border border-zinc-200 dark:border-sandow-border space-y-1.5">' +
            '<div class="flex flex-wrap items-center justify-between gap-1.5">' +
            '<span class="text-[10px] uppercase font-bold px-1.5 py-0.5 rounded border ' + prioCls + '">' + escapeHtml(prio) + '</span>' +
            '<span class="text-[10px] uppercase tracking-wider text-zinc-500">' + escapeHtml(r.category || 'coaching') + '</span>' +
            '</div>' +
            '<div class="font-bold text-xs sm:text-sm">' + escapeHtml(r.title || 'Action') + '</div>' +
            '<div class="text-zinc-700 dark:text-zinc-200 leading-relaxed">' + escapeHtml(r.action || '') + '</div>' +
            (r.rationale
              ? '<div class="text-[11px] text-zinc-500 dark:text-zinc-400 pt-1 border-t border-zinc-200/60 dark:border-zinc-800/60">' + escapeHtml(r.rationale) + '</div>'
              : '') +
            '</div>'
          );
        })
        .join('');
    }
  }

  function renderAnalyticsPage() {
    renderAnalyticsCharts();
    renderSnapshotSelector();
    const snaps = state.analyticsSnapshots || [];
    if (snaps.length > 0) {
      const chosen =
        snaps.find(function (s) {
          return String(s.snapshot_id) === String(state.analytics.selectedSnapshotId);
        }) || snaps[snaps.length - 1];
      renderAnalyticsSnapshot(chosen);
    } else {
      renderAnalyticsSnapshot(null);
    }
  }

  /* ----------------------- Event Wiring ----------------------- */
  function bindEvents() {
    // Theme toggle buttons
    document.querySelectorAll('.theme-toggle-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        const currentlyDark = document.documentElement.classList.contains('dark');
        applyTheme(currentlyDark ? 'light' : 'dark');
      });
    });

    // Connection status re-check
    document.querySelectorAll('.connection-status-btn').forEach(function (btn) {
      btn.addEventListener('click', async function () {
        document.querySelectorAll('.conn-label').forEach(function (el) { el.textContent = 'Checking...'; });
        try {
          const st = await rpc('checkConnectionStatus');
          renderConnectionStatus(st);
          showToast(st.adk_ok ? 'Drive & AI backend healthy.' : 'Google Sheet ready; AI backend unreachable.', st.adk_ok ? 'ok' : 'error');
        } catch (err) {
          renderConnectionStatus({ sheet_ok: false, adk_ok: false });
          showToast('Connection check failed: ' + err.message, 'error');
        }
      });
    });

    // Quarterly reminder banner
    document.getElementById('quarterlyReminderCta').addEventListener('click', function () {
      setActivePage('intake');
    });
    document.getElementById('quarterlyReminderDismiss').addEventListener('click', function () {
      state.reminderDismissed = true;
      renderQuarterlyReminder();
    });

    // Navigation buttons
    document.querySelectorAll('.nav-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        setActivePage(btn.getAttribute('data-nav'));
      });
    });

    // Manual "Rerun Quarterly Intake" button
    document.getElementById('rerunIntakeBtn').addEventListener('click', function () {
      startFreshIntakeConversation(true);
      showToast('Started a fresh quarterly intake session.', 'ok');
    });

    // Conversational Intake Chat form submit
    document.getElementById('intakeChatForm').addEventListener('submit', function (ev) {
      ev.preventDefault();
      const inputEl = document.getElementById('intakeChatInput');
      sendIntakeChatMessage(inputEl.value, null);
    });

    // Multi-select Quick Reply "Send Selected" button
    document.getElementById('intakeMultiSendBtn').addEventListener('click', function () {
      const kind = state.intake.multiSelectKind;
      const selected = state.intake.multiSelectedValues.slice();
      if (!kind || selected.length === 0) return;
      const preset = QUICK_REPLY_PRESETS[kind];
      const labels = preset.options
        .filter(function (o) { return selected.includes(o.value); })
        .map(function (o) { return o.label; });
      const cleanValues = selected.includes('none') ? [] : selected;
      const patch = {};
      patch[kind] = cleanValues;
      const message =
        kind === 'isolation_machines'
          ? (cleanValues.length ? 'Available isolation machines: ' + labels.join(', ') : 'No isolation machines available (free weights/bodyweight only).')
          : 'Preferred compound lifts: ' + labels.join(', ');
      state.intake.multiSelectedValues = [];
      sendIntakeChatMessage(message, patch);
    });

    // Approve & Save Plan button -> writes Profile + TrainingPlan (+90d next_intake_due) & navigates to Track Lifts
    document.getElementById('approvePlanBtn').addEventListener('click', async function () {
      if (!state.intake.draftPlan || state.intake.draftPlan.length === 0) return;
      const btn = document.getElementById('approvePlanBtn');
      btn.disabled = true;
      btn.textContent = 'Saving Plan to Google Sheet...';
      try {
        const resp = await rpc('approveAndSaveIntakePlan', {
          plan_id: state.intake.draftPlanId,
          quarter_label: state.intake.draftQuarterLabel,
          collected_state: state.intake.collectedState,
          sandow_report: state.intake.draftSandowReport || state.intake.latestSandowAssessment || {},
          training_plan: state.intake.draftPlan,
          photo_drive_file_id:
            (state.intake.latestSandowAssessment && state.intake.latestSandowAssessment.photo_drive_file_id) || '',
        });

        state.profile = resp.profile;
        state.trainingPlan = resp.training_plan || [];
        if (resp.measurement_entry) {
          state.bodyMeasurements.push(resp.measurement_entry);
        }

        state.intake.draftPlan = null;
        state.intake.isComplete = false;
        clearIntakeSessionStorage();

        renderUserBadge();
        renderQuarterlyReminder();
        renderTrainingPlan();
        renderDraftPlanCard();

        showToast('Quarterly TrainingPlan approved! Next check-in set for ' + resp.profile.next_intake_due + '.', 'ok');
        setActivePage('lifts');
      } catch (err) {
        showToast('Failed to save plan: ' + err.message, 'error');
      } finally {
        btn.disabled = false;
        btn.textContent = 'Approve & Save Plan \u2192';
      }
    });

    // Sandow Photo Picker with immediate client-side <=1024px JPEG compression & preview
    document.getElementById('visionPhotoInput').addEventListener('change', async function (ev) {
      const file = ev.target.files && ev.target.files[0];
      if (!file) return;
      try {
        const compressed = await resizeImageToBase64(file, 1024, 0.78);
        state.intake.pendingPhoto = compressed;
        document.getElementById('visionPhotoPreview').src = compressed.previewUrl;
        document.getElementById('visionPhotoMeta').textContent =
          compressed.width + '×' + compressed.height + ' JPEG · ~' + compressed.kb + ' KB';
        document.getElementById('visionPhotoPreviewWrap').classList.remove('hidden');
      } catch (err) {
        showToast('Photo error: ' + err.message, 'error');
      }
    });

    document.getElementById('visionPhotoClearBtn').addEventListener('click', function () {
      state.intake.pendingPhoto = null;
      document.getElementById('visionPhotoInput').value = '';
      document.getElementById('visionPhotoPreviewWrap').classList.add('hidden');
    });

    // Run Eugen Sandow Assessment (photo + measurements -> /v1/intake/sandow-assess -> save to Drive, Profile & BodyMeasurements)
    document.getElementById('visionAnalyzeBtn').addEventListener('click', async function () {
      const measurements = readMeasurementInputs();
      const hasMeasurements = Object.keys(measurements).length > 0;
      const photo = state.intake.pendingPhoto;

      if (!photo && !hasMeasurements) {
        showToast('Enter at least your wrist/height measurements or select a physique photo first.', 'error');
        return;
      }

      const btn = document.getElementById('visionAnalyzeBtn');
      btn.disabled = true;
      btn.textContent = photo ? 'Uploading to Drive & Analyzing Proportions...' : 'Computing Sandow Ratios...';

      try {
        const resp = await rpc('analyzePhysiquePhoto', {
          image_base64: photo ? photo.base64 : null,
          mime_type: photo ? photo.mimeType : 'image/jpeg',
          goal: state.intake.collectedState.goal || (state.profile && state.profile.goal) || null,
          measurements: measurements,
          pose_note: document.getElementById('visionPoseSelect').value,
        });

        if (resp.profile) state.profile = resp.profile;
        if (resp.measurement_entry) state.bodyMeasurements.push(resp.measurement_entry);

        const fullReport = resp.sandow_report || resp;
        state.intake.latestSandowAssessment = fullReport;
        state.intake.collectedState = Object.assign({}, state.intake.collectedState, measurements);

        renderSandowReport(fullReport);
        renderIntakePillars();
        saveIntakeSessionToStorage();

        showToast(
          photo
            ? 'Photo saved to SandowOS_Photos & Sandow report persisted!'
            : 'Sandow Golden Cut ratios calculated & saved to Profile!',
          'ok'
        );
      } catch (err) {
        showToast('Sandow assessment failed: ' + err.message, 'error');
      } finally {
        btn.disabled = false;
        btn.textContent = 'Run Eugen Sandow Assessment';
      }
    });

    // Auto Date/Time edit toggle on Track Lifts
    document.getElementById('liftEditTimeToggle').addEventListener('click', function () {
      state.liftsUi.customTimeEnabled = !state.liftsUi.customTimeEnabled;
      const wrap = document.getElementById('liftCustomTimeWrap');
      wrap.classList.toggle('hidden', !state.liftsUi.customTimeEnabled);
      if (state.liftsUi.customTimeEnabled && !document.getElementById('liftCustomTimestamp').value) {
        const localIso = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
        document.getElementById('liftCustomTimestamp').value = localIso;
      }
      updateAutoTimestampBadge();
    });
    document.getElementById('liftCustomTimestamp').addEventListener('change', updateAutoTimestampBadge);
    document.getElementById('liftResetTimeBtn').addEventListener('click', function () {
      state.liftsUi.customTimeEnabled = false;
      document.getElementById('liftCustomTimestamp').value = '';
      document.getElementById('liftCustomTimeWrap').classList.add('hidden');
      updateAutoTimestampBadge();
    });

    // Custom Exercise Search & Add
    const applyCustomExercise = function () {
      const query = String(document.getElementById('customExerciseSearch').value || '').trim();
      if (!query) return;
      const matchPlan = (state.trainingPlan || []).find(function (ex) {
        return String(ex.exercise_name || '').toLowerCase() === query.toLowerCase();
      });
      if (matchPlan) {
        selectExerciseForLogging(matchPlan);
        return;
      }
      const matchCatalog = EXERCISE_CATALOG.find(function (ex) {
        return ex.name.toLowerCase() === query.toLowerCase();
      });
      if (matchCatalog) {
        selectExerciseForLogging(matchCatalog);
      } else {
        selectExerciseForLogging({
          name: query,
          primary: document.getElementById('liftPrimaryMuscle').value || 'chest',
          secondary: [],
          rest: 90,
        });
      }
      showToast('Loaded "' + query + '" into set logger.', 'ok');
    };
    document.getElementById('addCustomExerciseBtn').addEventListener('click', applyCustomExercise);
    document.getElementById('customExerciseSearch').addEventListener('change', applyCustomExercise);

    document.getElementById('planExerciseSelect').addEventListener('change', function (ev) {
      const idx = ev.target.value;
      if (idx !== '' && state.trainingPlan[idx]) {
        selectExerciseForLogging(state.trainingPlan[idx]);
      }
    });

    // Update "Previous:" hint when exercise name changes manually
    document.getElementById('liftExerciseName').addEventListener('input', function (ev) {
      updatePreviousLiftHint(ev.target.value);
    });
    document.getElementById('liftSetNumber').addEventListener('input', function (ev) {
      document.getElementById('liftSetNumInline').textContent = ev.target.value || '1';
    });

    // Tap "Previous:" hint to copy weight & reps
    document.getElementById('previousLiftHint').addEventListener('click', function () {
      const prev = state.liftsUi.lastPreviousEntry;
      if (!prev) return;
      const kg = Number(prev.weight_kg || 0);
      document.getElementById('liftWeightInput').value =
        state.liftsUi.weightUnit === 'lb' ? Math.round(kg * KG_TO_LB * 2) / 2 : kg;
      document.getElementById('liftReps').value = Number(prev.reps || 8);
      if (prev.rpe) document.getElementById('liftRpe').value = prev.rpe;
      showToast('Filled from previous set.', 'ok');
    });

    // kg / lb Toggle
    document.getElementById('unitKgBtn').addEventListener('click', function () { setWeightUnit('kg'); });
    document.getElementById('unitLbBtn').addEventListener('click', function () { setWeightUnit('lb'); });

    // Sweaty-hand large +/- steppers
    document.getElementById('weightMinusBtn').addEventListener('click', function () {
      const input = document.getElementById('liftWeightInput');
      const step = state.liftsUi.weightUnit === 'lb' ? 5 : 2.5;
      input.value = Math.max(0, Math.round((Number(input.value || 0) - step) * 10) / 10);
    });
    document.getElementById('weightPlusBtn').addEventListener('click', function () {
      const input = document.getElementById('liftWeightInput');
      const step = state.liftsUi.weightUnit === 'lb' ? 5 : 2.5;
      input.value = Math.round((Number(input.value || 0) + step) * 10) / 10;
    });
    document.getElementById('repsMinusBtn').addEventListener('click', function () {
      const input = document.getElementById('liftReps');
      input.value = Math.max(1, Number(input.value || 1) - 1);
    });
    document.getElementById('repsPlusBtn').addEventListener('click', function () {
      const input = document.getElementById('liftReps');
      input.value = Math.min(100, Number(input.value || 0) + 1);
    });

    // Interactive tooltips for all mannequin scopes
    bindMannequinTooltips('lifts');
    bindMannequinTooltips('analytics');
    bindMannequinTooltips('intake');

    // Circular Rest Timer Controls (Start/Pause, Reset, -15s, +15s, Presets, Mode, Sound)
    document.getElementById('restTimerToggle').addEventListener('click', function () {
      if (state.restTimer.running) {
        stopRestTimer();
      } else {
        startRestTimer();
      }
    });
    document.getElementById('restTimerReset').addEventListener('click', function () {
      stopRestTimer();
      state.restTimer.remainingSeconds = state.restTimer.targetSeconds;
      state.restTimer.elapsedSeconds = 0;
      renderRestTimerUi();
    });
    document.getElementById('restMinus15').addEventListener('click', function () {
      if (state.restTimer.mode === 'countdown') {
        state.restTimer.remainingSeconds = Math.max(0, state.restTimer.remainingSeconds - 15);
        state.restTimer.targetSeconds = Math.max(15, state.restTimer.targetSeconds - 15);
      } else {
        state.restTimer.elapsedSeconds = Math.max(0, state.restTimer.elapsedSeconds - 15);
      }
      renderRestTimerUi();
    });
    document.getElementById('restPlus15').addEventListener('click', function () {
      if (state.restTimer.mode === 'countdown') {
        state.restTimer.remainingSeconds = Math.min(600, state.restTimer.remainingSeconds + 15);
        state.restTimer.targetSeconds = Math.max(state.restTimer.targetSeconds, state.restTimer.remainingSeconds);
      } else {
        state.restTimer.elapsedSeconds += 15;
      }
      renderRestTimerUi();
    });
    document.querySelectorAll('.rest-preset-btn[data-preset]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        const sec = Number(btn.getAttribute('data-preset') || 90);
        document.getElementById('liftRestPlanned').value = sec;
        setRestTimerTarget(sec, true);
      });
    });
    document.getElementById('restModeSwitchBtn').addEventListener('click', function () {
      stopRestTimer();
      state.restTimer.mode = state.restTimer.mode === 'countdown' ? 'stopwatch' : 'countdown';
      state.restTimer.elapsedSeconds = 0;
      state.restTimer.remainingSeconds = state.restTimer.targetSeconds;
      renderRestTimerUi();
    });
    document.getElementById('restSoundToggle').addEventListener('click', function () {
      state.restTimer.soundEnabled = !state.restTimer.soundEnabled;
      document.getElementById('restSoundToggle').textContent = state.restTimer.soundEnabled ? 'Sound On' : 'Muted';
    });

    // Log Lift Set -> Save immediately to LiftLogs, refresh 10-day Mannequin, auto-start rest countdown
    document.getElementById('liftLogForm').addEventListener('submit', async function (ev) {
      ev.preventDefault();
      const btn = document.getElementById('liftSubmitBtn');
      btn.disabled = true;
      btn.textContent = 'Saving Set...';
      try {
        const rawWeight = Number(document.getElementById('liftWeightInput').value || 0);
        const weightKg =
          state.liftsUi.weightUnit === 'lb'
            ? Math.round((rawWeight / KG_TO_LB) * 100) / 100
            : rawWeight;
        const plannedRest = Number(document.getElementById('liftRestPlanned').value || 90);

        let customIso = null;
        if (state.liftsUi.customTimeEnabled) {
          const localVal = document.getElementById('liftCustomTimestamp').value;
          if (localVal) customIso = new Date(localVal).toISOString();
        }

        const payload = {
          session_id: state.sessionId,
          timestamp_iso: customIso,
          exercise_name: document.getElementById('liftExerciseName').value,
          muscle_group_primary: document.getElementById('liftPrimaryMuscle').value,
          muscle_groups_secondary_csv: document.getElementById('liftSecondaryMuscles').value,
          set_number: Number(document.getElementById('liftSetNumber').value || 1),
          reps: Number(document.getElementById('liftReps').value || 0),
          weight_kg: weightKg,
          rpe: document.getElementById('liftRpe').value,
          rest_seconds_taken: state.restTimer.elapsedSeconds || plannedRest,
          notes: document.getElementById('liftNotes').value,
        };

        const resp = await rpc('logLiftSet', payload);
        state.liftLogs.push(resp.entry);
        if (resp.rolling_10d_muscles) {
          state.rolling10dMuscles = resp.rolling_10d_muscles;
        } else {
          state.rolling10dMuscles = computeLocalRolling10d_();
        }

        const nextSetNum = payload.set_number + 1;
        document.getElementById('liftSetNumber').value = nextSetNum;
        document.getElementById('liftSetNumInline').textContent = String(nextSetNum);

        renderLiftLogs();
        renderTodayPlanExercises();
        updatePreviousLiftHint(payload.exercise_name);
        renderRollingMannequin('lifts', state.rolling10dMuscles);

        // Auto-start circular countdown timer using exercise's planned rest_seconds
        setRestTimerTarget(plannedRest, true);
        showToast('Set #' + payload.set_number + ' logged! Rest timer started (' + plannedRest + 's).', 'ok');
      } catch (err) {
        showToast('Lift log error: ' + err.message, 'error');
      } finally {
        btn.disabled = false;
        btn.textContent = 'Log Set & Start Break Timer';
      }
    });

    // Nutrition: Date Navigation (Prev / Picker / Next / Today)
    document.getElementById('nutritionDatePicker').addEventListener('change', function (ev) {
      if (ev.target.value) {
        loadNutritionForDate(ev.target.value);
      }
    });
    document.getElementById('nutritionPrevDayBtn').addEventListener('click', function () {
      loadNutritionForDate(shiftDateIso(state.nutrition.selectedDate || getLocalDateIso(), -1));
    });
    document.getElementById('nutritionNextDayBtn').addEventListener('click', function () {
      loadNutritionForDate(shiftDateIso(state.nutrition.selectedDate || getLocalDateIso(), 1));
    });
    document.getElementById('nutritionTodayBtn').addEventListener('click', function () {
      loadNutritionForDate(getLocalDateIso());
    });

    // Nutrition: Targets Editor Toggle, Save & Reset
    document.getElementById('nutritionTargetsToggleBtn').addEventListener('click', function () {
      const panel = document.getElementById('nutritionTargetsPanel');
      const opening = panel.classList.contains('hidden');
      panel.classList.toggle('hidden');
      if (opening) populateTargetsForm();
    });
    document.getElementById('nutritionTargetsForm').addEventListener('submit', function (ev) {
      ev.preventDefault();
      const custom = {
        calories: Math.max(800, Number(document.getElementById('targetCalInput').value || 2400)),
        protein_g: Math.max(30, Number(document.getElementById('targetProInput').value || 160)),
        carbs_g: Math.max(0, Number(document.getElementById('targetCarbInput').value || 260)),
        fat_g: Math.max(15, Number(document.getElementById('targetFatInput').value || 70)),
        fiber_g: Math.max(10, Number(document.getElementById('targetFibInput').value || 35)),
      };
      state.nutrition.customTargets = custom;
      try {
        localStorage.setItem(NUTRITION_TARGETS_STORAGE_KEY, JSON.stringify(custom));
      } catch (_e) {
        // Ignore storage restrictions
      }
      document.getElementById('nutritionTargetsPanel').classList.add('hidden');
      renderNutritionSummary();
      showToast('Daily macro targets updated.', 'ok');
    });
    document.getElementById('nutritionResetTargetsBtn').addEventListener('click', function () {
      state.nutrition.customTargets = null;
      try {
        localStorage.removeItem(NUTRITION_TARGETS_STORAGE_KEY);
      } catch (_e) {
        // Ignore
      }
      populateTargetsForm();
      renderNutritionSummary();
      showToast('Macro targets reset to your Profile defaults.', 'ok');
    });

    // Nutrition: Meal Type Selector Pills (Breakfast, Lunch, Dinner, Snack)
    document.querySelectorAll('#nutritionMealTypeGroup .meal-type-pill').forEach(function (btn) {
      btn.addEventListener('click', function () {
        setSelectedMealType(btn.getAttribute('data-meal-type'));
      });
    });

    // Nutrition: Photo Capture & Gallery Upload (Client-Side Canvas Compression <=1024px JPEG)
    document.getElementById('nutritionPhotoInput').addEventListener('change', function (ev) {
      const file = ev.target.files && ev.target.files[0];
      if (file) handleNutritionPhotoSelected(file);
    });
    document.getElementById('nutritionGalleryInput').addEventListener('change', function (ev) {
      const file = ev.target.files && ev.target.files[0];
      if (file) handleNutritionPhotoSelected(file);
    });
    document.getElementById('nutritionPhotoClearBtn').addEventListener('click', clearPendingNutritionPhoto);
    document.getElementById('nutritionTextInput').addEventListener('input', updateNutritionInputModePill);

    // Nutrition: Manual Entry Fallback
    document.getElementById('nutritionManualEntryBtn').addEventListener('click', openManualNutritionDraft);

    // Nutrition Step 1: Estimate Macros via ADK /v1/nutrition/estimate (Shows Preview BEFORE Saving)
    document.getElementById('nutritionEstimateForm').addEventListener('submit', async function (ev) {
      ev.preventDefault();
      if (state.nutrition.estimating) return;

      const textDesc = String(document.getElementById('nutritionTextInput').value || '').trim();
      const photo = state.nutrition.pendingPhoto;
      if (!textDesc && !photo) {
        showToast('Attach a meal photo, type a description, or both before estimating.', 'error');
        return;
      }

      const btn = document.getElementById('nutritionEstimateBtn');
      state.nutrition.estimating = true;
      btn.disabled = true;
      btn.textContent = 'Estimating Macros with AI...';
      renderNutritionPreview();

      try {
        const resp = await rpc('estimateMealMacros', {
          meal_type: state.nutrition.mealType || 'lunch',
          text_description: textDesc || null,
          image_base64: photo ? photo.base64 : null,
          mime_type: photo ? photo.mimeType : 'image/jpeg',
        });

        const est = (resp && resp.estimate) || resp || {};
        const items = Array.isArray(est.detected_items)
          ? est.detected_items.map(function (it) {
              return {
                name: String(it.name || 'Food item'),
                portion: String(it.portion || '1 serving'),
                calories: round1(it.calories),
                protein_g: round1(it.protein_g),
                carbs_g: round1(it.carbs_g),
                fat_g: round1(it.fat_g),
                fiber_g: round1(it.fiber_g),
              };
            })
          : [];

        const baseTotals = {
          total_calories: round1(est.total_calories),
          protein_g: round1(est.protein_g),
          carbs_g: round1(est.carbs_g),
          fat_g: round1(est.fat_g),
          fiber_g: round1(est.fiber_g),
        };

        state.nutrition.draft = {
          isManual: false,
          meal_type: est.meal_type || state.nutrition.mealType || 'lunch',
          input_mode: est.input_mode || (photo ? 'photo' : 'text'),
          has_photo: Boolean(photo),
          has_text: Boolean(textDesc),
          description: est.description || textDesc || 'Estimated meal',
          confidence: est.confidence !== undefined ? Number(est.confidence) : 0.75,
          assumptions: Array.isArray(est.assumptions) ? est.assumptions : [],
          detected_items: items,
          total_calories: baseTotals.total_calories,
          protein_g: baseTotals.protein_g,
          carbs_g: baseTotals.carbs_g,
          fat_g: baseTotals.fat_g,
          fiber_g: baseTotals.fiber_g,
          baseSnapshot: {
            items: JSON.parse(JSON.stringify(items)),
            totals: Object.assign({}, baseTotals),
          },
          scaleFactor: 1,
          user_edited: false,
          photo: photo,
        };

        showToast('Macros estimated! Review or tweak below before saving.', 'ok');
      } catch (err) {
        showToast('Macro estimation failed: ' + err.message, 'error');
      } finally {
        state.nutrition.estimating = false;
        btn.disabled = false;
        btn.textContent = 'Estimate Macros';
        renderNutritionPreview();
        const card = document.getElementById('nutritionPreviewCard');
        if (card && !card.classList.contains('hidden')) {
          card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
      }
    });

    // Nutrition Preview Card: Discard / Cancel
    const discardPreview = function () {
      state.nutrition.draft = null;
      renderNutritionPreview();
    };
    document.getElementById('previewDiscardBtn').addEventListener('click', discardPreview);
    document.getElementById('previewCancelBtn').addEventListener('click', discardPreview);

    // Nutrition Preview Card: Editable Metadata
    document.getElementById('previewMealType').addEventListener('change', function (ev) {
      if (!state.nutrition.draft) return;
      state.nutrition.draft.meal_type = ev.target.value;
      state.nutrition.draft.user_edited = true;
    });
    document.getElementById('previewDescription').addEventListener('input', function (ev) {
      if (!state.nutrition.draft) return;
      state.nutrition.draft.description = ev.target.value;
      state.nutrition.draft.user_edited = true;
    });

    // Nutrition Preview Card: Quick Portion Scale Chips
    document.querySelectorAll('#previewScaleGroup .scale-chip').forEach(function (btn) {
      btn.addEventListener('click', function () {
        applyDraftScale(Number(btn.getAttribute('data-scale-factor') || 1));
      });
    });

    // Nutrition Preview Card: Add Item & Sum from Items
    document.getElementById('previewAddItemBtn').addEventListener('click', function () {
      if (!state.nutrition.draft) return;
      state.nutrition.draft.detected_items.push({
        name: '',
        portion: '1 serving',
        calories: 0,
        protein_g: 0,
        carbs_g: 0,
        fat_g: 0,
        fiber_g: 0,
      });
      state.nutrition.draft.scaleFactor = null;
      state.nutrition.draft.user_edited = true;
      renderPreviewScaleChips();
      renderPreviewItemsList();
    });
    document.getElementById('previewSyncTotalsBtn').addEventListener('click', sumDraftTotalsFromItems);

    // Nutrition Preview Card: Delegated Item Field Edits (preserves focus + delta-syncs totals)
    document.getElementById('previewItemsList').addEventListener('input', function (ev) {
      const d = state.nutrition.draft;
      if (!d) return;
      const field = ev.target.getAttribute('data-item-field');
      const row = ev.target.closest('[data-item-index]');
      if (!field || !row) return;
      const idx = Number(row.getAttribute('data-item-index'));
      const item = d.detected_items[idx];
      if (!item) return;

      d.user_edited = true;
      d.scaleFactor = null;
      renderPreviewScaleChips();

      if (field === 'name' || field === 'portion') {
        item[field] = ev.target.value;
        return;
      }

      const prevVal = Number(item[field] || 0);
      const nextVal = round1(ev.target.value);
      const delta = nextVal - prevVal;
      item[field] = nextVal;

      const totalKey = field === 'calories' ? 'total_calories' : field;
      d[totalKey] = round1(Number(d[totalKey] || 0) + delta);
      syncPreviewTotalInputsFromDraft();
    });

    document.getElementById('previewItemsList').addEventListener('click', function (ev) {
      const removeBtn = ev.target.closest('[data-remove-item]');
      if (!removeBtn || !state.nutrition.draft) return;
      const idx = Number(removeBtn.getAttribute('data-remove-item'));
      const removed = state.nutrition.draft.detected_items.splice(idx, 1)[0];
      if (removed) {
        state.nutrition.draft.total_calories = round1(state.nutrition.draft.total_calories - Number(removed.calories || 0));
        state.nutrition.draft.protein_g = round1(state.nutrition.draft.protein_g - Number(removed.protein_g || 0));
        state.nutrition.draft.carbs_g = round1(state.nutrition.draft.carbs_g - Number(removed.carbs_g || 0));
        state.nutrition.draft.fat_g = round1(state.nutrition.draft.fat_g - Number(removed.fat_g || 0));
        state.nutrition.draft.fiber_g = round1(state.nutrition.draft.fiber_g - Number(removed.fiber_g || 0));
      }
      state.nutrition.draft.scaleFactor = null;
      state.nutrition.draft.user_edited = true;
      renderPreviewScaleChips();
      renderPreviewItemsList();
      syncPreviewTotalInputsFromDraft();
    });

    // Nutrition Preview Card: Direct Total Macro Overrides
    [
      ['previewTotalCalories', 'total_calories'],
      ['previewTotalProtein', 'protein_g'],
      ['previewTotalCarbs', 'carbs_g'],
      ['previewTotalFat', 'fat_g'],
      ['previewTotalFiber', 'fiber_g'],
    ].forEach(function (pair) {
      document.getElementById(pair[0]).addEventListener('input', function (ev) {
        if (!state.nutrition.draft) return;
        state.nutrition.draft[pair[1]] = round1(ev.target.value);
        state.nutrition.draft.user_edited = true;
        state.nutrition.draft.scaleFactor = null;
        renderPreviewScaleChips();
        updatePreviewKcalSanityCheck();
      });
    });

    // Nutrition Step 2: Confirm & Save Reviewed Meal into NutritionLogs
    document.getElementById('previewConfirmSaveBtn').addEventListener('click', async function () {
      const d = state.nutrition.draft;
      if (!d || state.nutrition.saving) return;

      const desc = String(document.getElementById('previewDescription').value || '').trim();
      if (!desc) {
        showToast('Please enter a meal summary before saving.', 'error');
        document.getElementById('previewDescription').focus();
        return;
      }

      const btn = document.getElementById('previewConfirmSaveBtn');
      state.nutrition.saving = true;
      btn.disabled = true;
      btn.textContent = d.photo ? 'Saving Photo & Meal...' : 'Saving Meal...';

      try {
        const targetDate = state.nutrition.selectedDate || getLocalDateIso();
        const resp = await rpc('saveNutritionEntry', {
          meal_type: document.getElementById('previewMealType').value,
          input_mode: d.input_mode || (d.photo ? 'photo' : 'text'),
          description: desc,
          calories: round1(document.getElementById('previewTotalCalories').value),
          protein_g: round1(document.getElementById('previewTotalProtein').value),
          carbs_g: round1(document.getElementById('previewTotalCarbs').value),
          fat_g: round1(document.getElementById('previewTotalFat').value),
          fiber_g: round1(document.getElementById('previewTotalFiber').value),
          confidence: d.confidence,
          detected_items: d.detected_items,
          assumptions: d.assumptions,
          image_base64: d.photo ? d.photo.base64 : null,
          mime_type: d.photo ? d.photo.mimeType : 'image/jpeg',
          has_text: Boolean(d.has_text),
          user_edited: Boolean(d.user_edited),
          timestamp_iso: buildTimestampForSelectedDate(targetDate),
          date_iso: targetDate,
        });

        if (resp && resp.entry) {
          upsertGlobalNutritionCache(resp.entry);
          state.nutrition.dateEntries = filterCachedNutritionForDate(targetDate);
        }

        state.nutrition.draft = null;
        document.getElementById('nutritionTextInput').value = '';
        clearPendingNutritionPhoto();

        renderNutritionPreview();
        renderNutritionSummary();
        renderNutritionTable();
        showToast('Meal saved to NutritionLogs (' + Math.round(resp.entry.calories) + ' kcal).', 'ok');
      } catch (err) {
        showToast('Failed to save meal: ' + err.message, 'error');
      } finally {
        state.nutrition.saving = false;
        btn.disabled = false;
        btn.textContent = 'Confirm & Save Meal';
      }
    });

    // Nutrition History Table: Delegated Edit / Delete / Expand Itemized Breakdown
    document.getElementById('nutritionTableBody').addEventListener('click', async function (ev) {
      const btn = ev.target.closest('[data-action]');
      if (!btn) return;
      const action = btn.getAttribute('data-action');
      const entryId = btn.getAttribute('data-entry-id');

      if (action === 'toggle-items' && entryId) {
        state.nutrition.expandedEntryIds[entryId] = !state.nutrition.expandedEntryIds[entryId];
        renderNutritionTable();
        return;
      }
      if (action === 'start-edit' && entryId) {
        state.nutrition.editingEntryId = entryId;
        state.nutrition.confirmDeleteId = null;
        renderNutritionTable();
        return;
      }
      if (action === 'cancel-edit') {
        state.nutrition.editingEntryId = null;
        renderNutritionTable();
        return;
      }
      if (action === 'ask-delete' && entryId) {
        state.nutrition.confirmDeleteId = entryId;
        state.nutrition.editingEntryId = null;
        renderNutritionTable();
        return;
      }
      if (action === 'cancel-delete') {
        state.nutrition.confirmDeleteId = null;
        renderNutritionTable();
        return;
      }
      if (action === 'confirm-delete' && entryId) {
        btn.disabled = true;
        btn.textContent = '...';
        try {
          await rpc('deleteNutritionEntry', { entry_id: entryId });
          removeFromGlobalNutritionCache(entryId);
          state.nutrition.dateEntries = (state.nutrition.dateEntries || []).filter(function (r) {
            return String(r.entry_id) !== String(entryId);
          });
          delete state.nutrition.expandedEntryIds[entryId];
          state.nutrition.confirmDeleteId = null;
          renderNutritionSummary();
          renderNutritionTable();
          showToast('Meal entry deleted from NutritionLogs.', 'ok');
        } catch (err) {
          state.nutrition.confirmDeleteId = null;
          renderNutritionTable();
          showToast('Failed to delete entry: ' + err.message, 'error');
        }
      }
    });

    document.getElementById('nutritionTableBody').addEventListener('submit', async function (ev) {
      const form = ev.target.closest('.nutrition-inline-edit-form');
      if (!form) return;
      ev.preventDefault();
      const entryId = form.getAttribute('data-entry-id');
      const submitBtn = form.querySelector('button[type="submit"]');
      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = 'Saving...';
      }
      try {
        const resp = await rpc('updateNutritionEntry', {
          entry_id: entryId,
          meal_type: form.elements.meal_type.value,
          description: form.elements.description.value,
          calories: round1(form.elements.calories.value),
          protein_g: round1(form.elements.protein_g.value),
          carbs_g: round1(form.elements.carbs_g.value),
          fat_g: round1(form.elements.fat_g.value),
          fiber_g: round1(form.elements.fiber_g.value),
        });
        if (resp && resp.entry) {
          upsertGlobalNutritionCache(resp.entry);
          state.nutrition.dateEntries = (state.nutrition.dateEntries || []).map(function (r) {
            return String(r.entry_id) === String(entryId) ? resp.entry : r;
          });
        }
        state.nutrition.editingEntryId = null;
        renderNutritionSummary();
        renderNutritionTable();
        showToast('Meal entry updated in NutritionLogs.', 'ok');
      } catch (err) {
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = 'Save Changes';
        }
        showToast('Failed to update entry: ' + err.message, 'error');
      }
    });

    // Analytics: Time-Range Filter (14D | 30D | 90D | 1Y | All)
    document.querySelectorAll('#analyticsRangeGroup .range-pill').forEach(function (btn) {
      btn.addEventListener('click', function () {
        setAnalyticsRange(btn.getAttribute('data-analytics-range'));
      });
    });

    // Analytics: Selectable Exercise Dropdown for Strength Progression Chart
    document.getElementById('analyticsExerciseSelect').addEventListener('change', function (ev) {
      state.analytics.selectedExercise = ev.target.value;
      const filtered = getFilteredAnalyticsData();
      renderStrengthProgressionChart(filtered.lifts);
    });

    // Analytics: Body Measurements Series Toggle Chips
    document.querySelectorAll('#measurementSeriesToggles .meas-chip').forEach(function (btn) {
      btn.addEventListener('click', function () {
        const seriesKey = btn.getAttribute('data-meas-series');
        if (!seriesKey) return;
        const next = !state.analytics.visibleMeasurementSeries[seriesKey];
        state.analytics.visibleMeasurementSeries[seriesKey] = next;
        btn.classList.toggle('active', next);
        const filtered = getFilteredAnalyticsData();
        renderBodyMeasurementsChart(filtered.measurements, filtered.showingAllMeasurementsFallback);
      });
    });

    // Analytics: Horizon View Tabs (All 3 Horizons | Short-Term | Mid-Term | Long-Term)
    document.querySelectorAll('#analyticsHorizonTabs .horizon-tab').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.analytics.horizonView = btn.getAttribute('data-horizon-view') || 'all';
        applyAnalyticsHorizonView();
      });
    });

    // Analytics: Past Saved Snapshot Picker (Zero LLM re-calls)
    document.getElementById('analyticsSnapshotSelect').addEventListener('change', function (ev) {
      const snapId = ev.target.value;
      if (!snapId) return;
      const match = (state.analyticsSnapshots || []).find(function (s) {
        return String(s.snapshot_id) === String(snapId);
      });
      if (match) {
        renderAnalyticsSnapshot(match);
      }
    });

    // Analytics: Generate AI Progress Assessment (calls ADK /v1/analytics/assess & saves to AnalyticsSnapshots)
    document.getElementById('generateAnalyticsBtn').addEventListener('click', async function () {
      if (state.analytics.generating) return;
      const btn = document.getElementById('generateAnalyticsBtn');
      state.analytics.generating = true;
      btn.disabled = true;
      btn.textContent = 'Generating AI Assessment...';
      document.getElementById('analyticsAssessLoading').classList.remove('hidden');
      document.getElementById('analyticsAssessEmpty').classList.add('hidden');
      try {
        const resp = await rpc('generateAnalyticsAssessment', {
          range_key: state.analytics.range || '90d',
        });
        if (resp && resp.snapshot) {
          state.analyticsSnapshots.push(resp.snapshot);
          state.analytics.justGeneratedId = resp.snapshot.snapshot_id;
          state.analytics.selectedSnapshotId = resp.snapshot.snapshot_id;
          renderAnalyticsSnapshot(resp.snapshot);
        }
        showToast('AI Progress Assessment generated & saved to AnalyticsSnapshots!', 'ok');
      } catch (err) {
        const fallbackSnap =
          (state.analyticsSnapshots || []).find(function (s) {
            return String(s.snapshot_id) === String(state.analytics.selectedSnapshotId);
          }) || null;
        renderAnalyticsSnapshot(fallbackSnap);
        showToast('Analytics error: ' + err.message, 'error');
      } finally {
        state.analytics.generating = false;
        btn.disabled = false;
        btn.textContent = 'Generate AI Progress Assessment';
        document.getElementById('analyticsAssessLoading').classList.add('hidden');
      }
    });
  }

  /* ----------------------- Bootstrap ----------------------- */
  async function init() {
    initTheme();
    state.nutrition.selectedDate = getLocalDateIso();
    state.nutrition.customTargets = loadCustomNutritionTargets();
    setSelectedMealType(defaultMealTypeForNow());
    bindEvents();
    setActivePage('intake');
    populateExerciseCatalog();
    updateAutoTimestampBadge();
    setInterval(updateAutoTimestampBadge, 30000);
    renderRestTimerUi();
    updateLiftsMannequin();
    renderNutritionLogs();

    try {
      const data = await rpc('bootstrapApp');
      if (data && data.authorized === false) {
        renderConnectionStatus({ sheet_ok: false, adk_ok: false });
        renderAuthRequiredCard(data);
        return;
      }

      state.user = data.user;
      state.profile = data.profile;
      state.intakeReminder = data.intake_reminder || null;
      state.trainingPlan = data.training_plan || [];
      state.liftLogs = data.lift_logs || [];
      state.rolling10dMuscles = data.rolling_10d_muscles || computeLocalRolling10d_();
      state.nutritionLogs = data.nutrition_logs || [];
      state.bodyMeasurements = data.body_measurements || [];
      state.analyticsSnapshots = data.analytics_snapshots || [];

      populateExerciseCatalog();

      if (data.spreadsheet_url) {
        ['sheetLinkDesktop', 'sheetLinkMobile'].forEach(function (id) {
          const el = document.getElementById(id);
          if (el) {
            el.href = data.spreadsheet_url;
            el.classList.remove('hidden');
          }
        });
      }
      if (data.folder_url) {
        const folderEl = document.getElementById('folderLinkDesktop');
        if (folderEl) {
          folderEl.href = data.folder_url;
          folderEl.classList.remove('hidden');
        }
      }

      renderUserBadge();
      renderConnectionStatus(data.connection_status);
      renderQuarterlyReminder();
      renderIntakePage();
      renderLiftLogs();
      renderRollingMannequin('lifts', state.rolling10dMuscles);
      if (state.trainingPlan.length > 0 && !document.getElementById('liftExerciseName').value) {
        selectExerciseForLogging(state.trainingPlan[0]);
      }
      renderNutritionLogs();
      renderSnapshotSelector();
      if (state.analyticsSnapshots.length > 0) {
        const latestSnap = state.analyticsSnapshots
          .slice()
          .sort(function (a, b) {
            return String(b.generated_at || '').localeCompare(String(a.generated_at || ''));
          })[0];
        renderAnalyticsSnapshot(latestSnap);
      } else {
        renderAnalyticsSnapshot(null);
      }

      document.getElementById('globalLoading').classList.add('hidden');
      document.getElementById('appMain').classList.remove('hidden');

      if (data.first_login_sheet_created) {
        showToast(
          data.storage_mode === 'local'
            ? 'Initialized your local SandowOS data store!'
            : 'Created SandowOS_DB in your Google Drive ("SandowOS Fitness Data")!',
          'ok'
        );
      }
    } catch (err) {
      renderConnectionStatus({ sheet_ok: false, adk_ok: false });
      showToast('Initialization failed: ' + err.message, 'error', err.correlationId);
      document.getElementById('globalLoading').innerHTML =
        '<div class="sandow-card p-5 border-red-800 bg-red-950/50 text-sm text-red-200 space-y-1">' +
        '<div><strong>Initialization failed:</strong> ' + escapeHtml(err.friendlyMessage || err.message) + '</div>' +
        (err.correlationId
          ? '<div class="font-mono text-xs text-red-300/80">Reference ID: ' + escapeHtml(err.correlationId) + '</div>'
          : '') +
        '</div>';
    }
  }

  document.addEventListener('DOMContentLoaded', init);
})();
