const initialHistory = window.INITIAL_HISTORY || [];
let currentRange = '2h';
let sliderTouched = false;
let settingsPassword = null;

function exportStats(dataset, format) {
    const url = '/api/export?dataset=' + encodeURIComponent(dataset) + '&format=' + encodeURIComponent(format);
    window.location.href = url;
}

const commonOptions = {
    responsive: true,
    maintainAspectRatio: false,
    animation: { duration: 350 },
    interaction: { mode: 'index', intersect: false },
    plugins: {
        legend: { labels: { color: '#ccc', boxWidth: 12, font: { size: 11 } } }
    },
    scales: {
        x: {
            ticks: { color: '#888', maxTicksLimit: 8, font: { size: 10 } },
            grid: { color: '#2a2a2a' }
        }
    }
};

const socChart = new Chart(document.getElementById('socChart'), {
    type: 'line',
    data: {
        labels: initialHistory.map(i => i.time),
        datasets: [
            {
                label: 'Powerwall (%)',
                data: initialHistory.map(i => i.level),
                borderColor: '#4caf50',
                borderWidth: 1.5,
                fill: false,
                pointRadius: 0,
                tension: 0.2,
                spanGaps: true
            },
            {
                label: 'Deye (%)',
                data: initialHistory.map(i => i.deye_soc !== undefined ? i.deye_soc : null),
                borderColor: '#42a5f5',
                borderWidth: 1.5,
                fill: false,
                pointRadius: 0,
                tension: 0.2,
                spanGaps: true
            }
        ]
    },
    options: {
        ...commonOptions,
        scales: {
            ...commonOptions.scales,
            y: {
                min: 0,
                max: 100,
                ticks: { color: '#888', font: { size: 10 } },
                grid: { color: '#2a2a2a' }
            }
        }
    }
});

const powerChart = new Chart(document.getElementById('powerChart'), {
    type: 'line',
    data: {
        labels: initialHistory.map(i => i.time),
        datasets: [
            {
                label: 'Будинок',
                data: initialHistory.map(i => i.load),
                borderColor: '#ffffff',
                borderWidth: 1.5,
                pointRadius: 0,
                tension: 0.2,
                spanGaps: true
            },
            {
                label: 'Мережа',
                data: initialHistory.map(i => i.site),
                borderColor: '#ff9800',
                borderWidth: 1.5,
                pointRadius: 0,
                tension: 0.2,
                spanGaps: true
            },
            {
                label: 'Батарея PW',
                data: initialHistory.map(i => i.battery),
                borderColor: '#42a5f5',
                borderWidth: 1.5,
                pointRadius: 0,
                tension: 0.2,
                spanGaps: true
            },
            {
                label: 'Deye навант.',
                data: initialHistory.map(i => i.deye_load !== undefined ? i.deye_load : null),
                borderColor: '#ab47bc',
                borderWidth: 1.5,
                pointRadius: 0,
                tension: 0.2,
                spanGaps: true
            }
        ]
    },
    options: {
        ...commonOptions,
        scales: {
            ...commonOptions.scales,
            y: {
                ticks: { color: '#888', font: { size: 10 } },
                grid: { color: '#2a2a2a' }
            }
        }
    }
});

const voltageChart = new Chart(document.getElementById('voltageChart'), {
    type: 'line',
    data: {
        labels: initialHistory.map(i => i.time),
        datasets: [
            {
                label: 'L1',
                data: initialHistory.map(i => i.v1 !== undefined ? i.v1 : null),
                borderColor: '#ef5350',
                borderWidth: 1.5,
                pointRadius: 0,
                tension: 0.2,
                spanGaps: true
            },
            {
                label: 'L2',
                data: initialHistory.map(i => i.v2 !== undefined ? i.v2 : null),
                borderColor: '#4caf50',
                borderWidth: 1.5,
                pointRadius: 0,
                tension: 0.2,
                spanGaps: true
            },
            {
                label: 'L3',
                data: initialHistory.map(i => i.v3 !== undefined ? i.v3 : null),
                borderColor: '#42a5f5',
                borderWidth: 1.5,
                pointRadius: 0,
                tension: 0.2,
                spanGaps: true
            }
        ]
    },
    options: {
        ...commonOptions,
        scales: {
            ...commonOptions.scales,
            y: {
                suggestedMin: 180,
                suggestedMax: 250,
                ticks: { color: '#888', font: { size: 10 } },
                grid: { color: '#2a2a2a' }
            }
        }
    }
});

function setRange(rangeKey) {
    currentRange = rangeKey;
    document.querySelectorAll('.range-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.range === rangeKey);
    });
    fetchDashboardData();
}

function openSettingsModal() {
    sliderTouched = false;
    settingsPassword = null;
    document.getElementById('reserveFeedback').textContent = '';
    document.getElementById('voltageFeedback').textContent = '';
    document.getElementById('settingsAuthFeedback').textContent = '';

    const pwdInput = document.getElementById('settingsPwdInput');
    pwdInput.value = '';
    document.getElementById('settingsAuthSection').classList.remove('hidden');
    document.getElementById('settingsControlsSection').classList.add('hidden');

    document.getElementById('settingsModal').classList.remove('hidden');
    setTimeout(() => pwdInput.focus(), 50);
}

function closeSettingsModal() {
    settingsPassword = null;
    document.getElementById('settingsPwdInput').value = '';
    document.getElementById('settingsModal').classList.add('hidden');
}

function handleBackdropClick(event) {
    if (event.target && event.target.id === 'settingsModal') {
        closeSettingsModal();
    }
}

document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') {
        const modal = document.getElementById('settingsModal');
        if (modal && !modal.classList.contains('hidden')) {
            closeSettingsModal();
        }
    }
});

function populateVoltageInputs(vs) {
    if (!vs) return;
    if (vs.min_reserve_pct !== undefined) document.getElementById('minReserveInput').value = vs.min_reserve_pct;
    if (vs.max_reserve_pct !== undefined) document.getElementById('maxReserveInput').value = vs.max_reserve_pct;
    if (vs.charge_stop_v !== undefined) document.getElementById('chargeStopVInput').value = vs.charge_stop_v;
    if (vs.charge_start_v !== undefined) document.getElementById('chargeStartVInput').value = vs.charge_start_v;
    if (vs.fast_charge_start_v !== undefined) document.getElementById('fastChargeStartVInput').value = vs.fast_charge_start_v;
    if (vs.fast_charge_stop_v !== undefined) document.getElementById('fastChargeStopVInput').value = vs.fast_charge_stop_v;
    if (vs.offgrid_enter_v !== undefined) document.getElementById('offgridEnterVInput').value = vs.offgrid_enter_v;
    if (vs.offgrid_exit_v !== undefined) document.getElementById('offgridExitVInput').value = vs.offgrid_exit_v;
    if (vs.pw_low_bat_pct !== undefined) document.getElementById('pwLowBatInput').value = vs.pw_low_bat_pct;
    if (vs.deye_low_bat_pct !== undefined) document.getElementById('deyeLowBatInput').value = vs.deye_low_bat_pct;
}

async function submitSettingsAuth(event) {
    event.preventDefault();
    const pwdInput = document.getElementById('settingsPwdInput');
    const authBtn = document.getElementById('settingsAuthBtn');
    const feedback = document.getElementById('settingsAuthFeedback');
    const pwd = pwdInput.value;

    if (!pwd) {
        feedback.textContent = 'Введіть пароль';
        feedback.style.color = '#ef5350';
        return;
    }

    authBtn.disabled = true;
    feedback.textContent = 'Перевірка пароля...';
    feedback.style.color = '#9e9e9e';

    try {
        const response = await fetch('/api/settings/auth', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ password: pwd })
        });
        const res = await response.json();

        if (!response.ok || !res.ok) {
            throw new Error(res.error || 'Невірний пароль');
        }

        settingsPassword = pwd;
        if (res.voltage_settings) {
            populateVoltageInputs(res.voltage_settings);
        }
        document.getElementById('settingsAuthSection').classList.add('hidden');
        document.getElementById('settingsControlsSection').classList.remove('hidden');
    } catch (err) {
        feedback.textContent = err.message;
        feedback.style.color = '#ef5350';
        pwdInput.select();
    } finally {
        authBtn.disabled = false;
    }
}

function onReserveSliderInput(val) {
    sliderTouched = true;
    document.getElementById('reserveTargetVal').textContent = val + '%';
}

function setReservePreset(val) {
    sliderTouched = true;
    document.getElementById('reserveSlider').value = val;
    document.getElementById('reserveTargetVal').textContent = val + '%';
}

async function applyReserve() {
    const slider = document.getElementById('reserveSlider');
    const btn = document.getElementById('reserveApplyBtn');
    const feedback = document.getElementById('reserveFeedback');
    const targetVal = parseInt(slider.value, 10);

    btn.disabled = true;
    feedback.textContent = 'Надсилання команди на шлюз...';
    feedback.style.color = '#9e9e9e';

    try {
        const response = await fetch('/api/reserve', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ reserve: targetVal, password: settingsPassword })
        });
        const res = await response.json();

        if (response.status === 401) {
            openSettingsModal();
            document.getElementById('settingsAuthFeedback').textContent = 'Сесію скинуто, введіть пароль знову';
            document.getElementById('settingsAuthFeedback').style.color = '#ef5350';
            return;
        }

        if (!response.ok || !res.ok) {
            throw new Error(res.error || 'Не вдалося змінити резерв');
        }

        sliderTouched = false;
        document.getElementById('reserveVal').textContent = 'Резерв: ' + res.reserve + '%';
        document.getElementById('modalCurrentReserve').textContent = res.reserve + '%';
        feedback.textContent = 'Ліміт резерву успішно встановлено на ' + res.reserve + '%';
        feedback.style.color = '#4caf50';
        fetchDashboardData();
    } catch (err) {
        feedback.textContent = 'Помилка: ' + err.message;
        feedback.style.color = '#ef5350';
    } finally {
        btn.disabled = false;
    }
}

async function saveVoltageSettings() {
    const btn = document.getElementById('voltageSaveBtn');
    const feedback = document.getElementById('voltageFeedback');

    const payload = {
        password: settingsPassword,
        min_reserve_pct: document.getElementById('minReserveInput').value,
        max_reserve_pct: document.getElementById('maxReserveInput').value,
        charge_stop_v: document.getElementById('chargeStopVInput').value,
        charge_start_v: document.getElementById('chargeStartVInput').value,
        fast_charge_start_v: document.getElementById('fastChargeStartVInput').value,
        fast_charge_stop_v: document.getElementById('fastChargeStopVInput').value,
        offgrid_enter_v: document.getElementById('offgridEnterVInput').value,
        offgrid_exit_v: document.getElementById('offgridExitVInput').value,
        pw_low_bat_pct: document.getElementById('pwLowBatInput').value,
        deye_low_bat_pct: document.getElementById('deyeLowBatInput').value
    };

    btn.disabled = true;
    feedback.textContent = 'Збереження у файл...';
    feedback.style.color = '#9e9e9e';

    try {
        const response = await fetch('/api/voltage-settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        const res = await response.json();

        if (response.status === 401) {
            openSettingsModal();
            document.getElementById('settingsAuthFeedback').textContent = 'Сесію скинуто, введіть пароль знову';
            document.getElementById('settingsAuthFeedback').style.color = '#ef5350';
            return;
        }

        if (!response.ok || !res.ok) {
            throw new Error(res.error || 'Помилка збереження параметрів');
        }

        if (res.voltage_settings) {
            populateVoltageInputs(res.voltage_settings);
        }
        feedback.textContent = 'Параметри успішно збережено у файл';
        feedback.style.color = '#4caf50';
    } catch (err) {
        feedback.textContent = 'Помилка: ' + err.message;
        feedback.style.color = '#ef5350';
    } finally {
        btn.disabled = false;
    }
}

async function sendTestAlert(target) {
    const feedback = document.getElementById('voltageFeedback');
    const btnMap = {
        powerwall: 'testPwAlertBtn',
        deye: 'testDeyeAlertBtn',
        pw_comm: 'testPwCommBtn',
        deye_comm: 'testDeyeCommBtn'
    };
    const btn = document.getElementById(btnMap[target] || 'testPwAlertBtn');
    const pwLowVal = document.getElementById('pwLowBatInput').value;
    const deyeLowVal = document.getElementById('deyeLowBatInput').value;

    btn.disabled = true;
    feedback.textContent = 'Надсилання тестового сповіщення в Telegram...';
    feedback.style.color = '#9e9e9e';

    try {
        const response = await fetch('/api/test-alert', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                password: settingsPassword,
                target: target,
                pw_low_bat_pct: pwLowVal,
                deye_low_bat_pct: deyeLowVal
            })
        });
        const res = await response.json();

        if (response.status === 401) {
            openSettingsModal();
            document.getElementById('settingsAuthFeedback').textContent = 'Сесію скинуто, введіть пароль знову';
            document.getElementById('settingsAuthFeedback').style.color = '#ef5350';
            return;
        }

        if (!response.ok || !res.ok) {
            throw new Error(res.error || 'Не вдалося надіслати повідомлення');
        }

        feedback.textContent = res.message || 'Тестове повідомлення надіслано';
        feedback.style.color = '#4caf50';
    } catch (err) {
        feedback.textContent = 'Помилка Telegram: ' + err.message;
        feedback.style.color = '#ef5350';
    } finally {
        btn.disabled = false;
    }
}

function formatAutonomyEta(kwh, kw) {
    if (!kw || kw < 0.05) return '∞';
    const totalMin = Math.round((kwh / kw) * 60);
    if (totalMin <= 0) return '0 хв';
    const h = Math.floor(totalMin / 60);
    const m = totalMin % 60;
    return h > 0 ? `~${h} год ${String(m).padStart(2, '0')} хв` : `~${m} хв`;
}

let isFetching = false;

async function fetchDashboardData() {
    if (isFetching) return;
    isFetching = true;

    try {
        const response = await fetch('/api/data?range=' + encodeURIComponent(currentRange), {
            cache: 'no-store'
        });
        const payload = await response.json();

        if (!response.ok || payload.error) {
            throw new Error(payload.error || 'Помилка відповіді сервера');
        }

        document.getElementById('errorBox').classList.add('hidden');
        document.getElementById('mainContent').classList.remove('hidden');
        document.getElementById('liveDot').classList.remove('offline');

        const pwBadge = document.getElementById('pwBadge');
        pwBadge.textContent = payload.pw_online ? 'Онлайн' : 'Офлайн';
        pwBadge.className = 'deye-badge' + (payload.pw_online ? '' : ' offline');

        const pwAutoBadge = document.getElementById('pwAutoBadge');
        if (pwAutoBadge && payload.automation) {
            if (payload.automation.forced_offgrid) {
                pwAutoBadge.textContent = 'Автоматика: Off-Grid';
                pwAutoBadge.className = 'auto-badge offgrid';
            } else if (payload.automation.charge_paused) {
                pwAutoBadge.textContent = 'Автоматика: заряд стоп';
                pwAutoBadge.className = 'auto-badge paused';
            } else if (payload.automation.fast_charge_active) {
                pwAutoBadge.textContent = 'Автоматика: швидкий заряд';
                pwAutoBadge.className = 'auto-badge fast';
            } else {
                pwAutoBadge.textContent = '';
                pwAutoBadge.className = 'auto-badge hidden';
            }
        }

        document.getElementById('levelVal').textContent = payload.level + '%';
        document.getElementById('levelBar').style.width = payload.level_num + '%';
        document.getElementById('loadVal').textContent = payload.load_kw + ' кВт';
        document.getElementById('batVal').textContent = payload.bat_kw + ' кВт';

        const batStatusEl = document.getElementById('batStatus');
        batStatusEl.textContent = payload.bat_status;
        batStatusEl.className = 'deye-box-sub ' + payload.bat_class;

        document.getElementById('siteVal').textContent = payload.site_kw + ' кВт';
        const siteStatusEl = document.getElementById('siteStatus');
        siteStatusEl.textContent = payload.site_status;
        siteStatusEl.className = 'deye-box-sub ' + payload.site_class;

        const pwAvailKwh = Math.max(0, ((Number(payload.level_num) || 0) - 5) * ((Number(payload.pw_capacity_kwh) || 13.5) / 100));
        const pwBatKw = Number(payload.bat_kw) || 0;
        const pwLoadKw = Number(payload.load_kw) || 0;
        const pwEta = formatAutonomyEta(pwAvailKwh, pwBatKw > 0.05 ? pwBatKw : pwLoadKw);
        document.getElementById('reserveVal').textContent = 'Резерв: ' + payload.reserve + '%  •  Запас: ' + pwEta;
        const modalCurrRes = document.getElementById('modalCurrentReserve');
        if (modalCurrRes) {
            modalCurrRes.textContent = payload.reserve + '%';
        }
        if (!sliderTouched && payload.reserve !== '—') {
            const resNum = parseInt(payload.reserve, 10);
            if (!isNaN(resNum)) {
                document.getElementById('reserveSlider').value = resNum;
                document.getElementById('reserveTargetVal').textContent = resNum + '%';
            }
        }

        if (payload.deye) {
            const deyeBadge = document.getElementById('deyeBadge');
            deyeBadge.textContent = payload.deye.online ? 'Онлайн' : 'Офлайн';
            deyeBadge.className = 'deye-badge' + (payload.deye.online ? '' : ' offline');

            document.getElementById('deyeSocVal').textContent = payload.deye.soc + '%';
            const dSoc = Number(payload.deye.soc_num ?? payload.deye.soc ?? 0);
            const dAvailKwh = Math.max(0, (dSoc - 10) * ((Number(payload.deye_capacity_kwh) || 16.08) / 100));
            const dBatKw = (Number(payload.deye.bat_w) || 0) / 1000;
            const dLoadKw = (Number(payload.deye.load_w) || 0) / 1000;
            const dEta = payload.deye.online ? formatAutonomyEta(dAvailKwh, dBatKw > 0.05 ? dBatKw : dLoadKw) : '—';
            document.getElementById('deyeBatVVal').textContent = payload.deye.bat_v + ' В  •  Запас: ' + dEta;
            document.getElementById('deyeSocBar').style.width = payload.deye.soc_num + '%';

            document.getElementById('deyeBatWVal').textContent = (typeof payload.deye.bat_w === 'number' ? (payload.deye.bat_w / 1000).toFixed(2) : payload.deye.bat_w) + ' кВт';
            const deyeBatStatusEl = document.getElementById('deyeBatStatus');
            deyeBatStatusEl.textContent = payload.deye.bat_status;
            deyeBatStatusEl.className = 'deye-box-sub ' + payload.deye.bat_class;

            document.getElementById('deyeGridWVal').textContent = payload.deye.grid_v + ' В';
            document.getElementById('deyeGridVVal').textContent = (typeof payload.deye.grid_w === 'number' ? (payload.deye.grid_w / 1000).toFixed(2) : payload.deye.grid_w) + ' кВт';
            document.getElementById('deyeLoadWVal').textContent = (typeof payload.deye.load_w === 'number' ? (payload.deye.load_w / 1000).toFixed(2) : payload.deye.load_w) + ' кВт';
        }

        const vL1El = document.getElementById('vL1Val');
        vL1El.textContent = payload.v_l1 + ' В';
        vL1El.className = 'phase-val ' + payload.v_l1_class;

        const vL2El = document.getElementById('vL2Val');
        vL2El.textContent = payload.v_l2 + ' В';
        vL2El.className = 'phase-val ' + payload.v_l2_class;

        const vL3El = document.getElementById('vL3Val');
        vL3El.textContent = payload.v_l3 + ' В';
        vL3El.className = 'phase-val ' + payload.v_l3_class;

        document.getElementById('iL1Val').textContent = payload.i_l1 + ' А';
        document.getElementById('iL2Val').textContent = payload.i_l2 + ' А';
        document.getElementById('iL3Val').textContent = payload.i_l3 + ' А';

        document.getElementById('pL1Val').textContent = payload.p_l1 + ' кВт';
        document.getElementById('pL2Val').textContent = payload.p_l2 + ' кВт';
        document.getElementById('pL3Val').textContent = payload.p_l3 + ' кВт';

        if (payload.energy) {
            document.getElementById('prevMonthLbl').textContent = payload.energy.prev_month_label;
            document.getElementById('prevMonthVal').textContent = payload.energy.prev_month_kwh;
            document.getElementById('currMonthLbl').textContent = payload.energy.curr_month_label;
            document.getElementById('currMonthVal').textContent = payload.energy.curr_month_kwh;
            document.getElementById('dayBeforeLbl').textContent = payload.energy.day_before_label;
            document.getElementById('dayBeforeVal').textContent = payload.energy.day_before_kwh;
            document.getElementById('yesterdayLbl').textContent = payload.energy.yesterday_label;
            document.getElementById('yesterdayVal').textContent = payload.energy.yesterday_kwh;
            document.getElementById('todayLbl').textContent = payload.energy.today_label;
            document.getElementById('todayVal').textContent = payload.energy.today_kwh;
        }

        document.getElementById('syncStatus').textContent =
            'Живе оновлення кожні 5 сек. • Оновлено о ' + payload.updated_at;

        const hist = payload.history || [];
        const labels = hist.map(i => i.time);

        socChart.data.labels = labels;
        socChart.data.datasets[0].data = hist.map(i => i.level);
        socChart.data.datasets[1].data = hist.map(i => i.deye_soc !== undefined ? i.deye_soc : null);
        socChart.update('none');

        powerChart.data.labels = labels;
        powerChart.data.datasets[0].data = hist.map(i => i.load);
        powerChart.data.datasets[1].data = hist.map(i => i.site);
        powerChart.data.datasets[2].data = hist.map(i => i.battery);
        powerChart.data.datasets[3].data = hist.map(i => i.deye_load !== undefined ? i.deye_load : null);
        powerChart.update('none');

        voltageChart.data.labels = labels;
        voltageChart.data.datasets[0].data = hist.map(i => i.v1 !== undefined ? i.v1 : null);
        voltageChart.data.datasets[1].data = hist.map(i => i.v2 !== undefined ? i.v2 : null);
        voltageChart.data.datasets[2].data = hist.map(i => i.v3 !== undefined ? i.v3 : null);
        voltageChart.update('none');
    } catch (err) {
        document.getElementById('liveDot').classList.add('offline');
        document.getElementById('errorText').textContent = err.message;
        document.getElementById('errorBox').classList.remove('hidden');
    } finally {
        isFetching = false;
    }
}

setInterval(fetchDashboardData, 5000);

/* --- ПІДТРИМКА АВТОПРИХОВУВАННЯ DEYE ПРИ DEYE_ENABLED=false --- */
(function () {
    function applyDeyeVisibility(enabled) {
        const deyeBadge = document.getElementById('deyeBadge');
        if (deyeBadge) {
            const deyeCard = deyeBadge.closest('.card');
            if (deyeCard) {
                deyeCard.classList.toggle('hidden', !enabled);
            }
        }

        const testDeyeBatBtn = document.querySelector('[data-alert-type="deye_low_bat"]');
        const testDeyeCommBtn = document.querySelector('[data-alert-type="deye_comm"]');
        if (testDeyeBatBtn) testDeyeBatBtn.classList.toggle('hidden', !enabled);
        if (testDeyeCommBtn) testDeyeCommBtn.classList.toggle('hidden', !enabled);

        const deyeLowInput = document.getElementById('deyeLowBatInput');
        if (deyeLowInput) {
            const fieldWrap = deyeLowInput.closest('.voltage-field');
            if (fieldWrap) fieldWrap.classList.toggle('hidden', !enabled);
        }

        const h1 = document.querySelector('.topbar h1');
        if (h1 && !enabled && h1.textContent.includes('Deye')) {
            h1.textContent = 'Tesla Powerwall';
            document.title = 'Tesla Powerwall — Моніторинг';
        }

        if (typeof socChart !== 'undefined' && socChart.data && socChart.data.datasets.length > 1) {
            socChart.data.datasets[1].hidden = !enabled;
            socChart.update('none');
        }
        if (typeof powerChart !== 'undefined' && powerChart.data && powerChart.data.datasets.length > 3) {
            powerChart.data.datasets[3].hidden = !enabled;
            powerChart.update('none');
        }
    }

    const origFetch = window.fetch;
    window.fetch = async function (...args) {
        const res = await origFetch.apply(this, args);
        try {
            const url = typeof args[0] === 'string' ? args[0] : (args[0] && args[0].url) || '';
            if (url.includes('/api/data')) {
                const clone = res.clone();
                clone.json().then(data => {
                    if (data && data.deye && typeof data.deye.enabled === 'boolean') {
                        applyDeyeVisibility(data.deye.enabled);
                    }
                }).catch(() => {});
            }
        } catch (e) {}
        return res;
    };
})();
setInterval(() => { if (window.__deyeDisabled) document.querySelectorAll(".test-alert-btn").forEach(b => { if (b.textContent.includes("Deye")) b.style.display = "none"; }); }, 500);
(function() {
  const DEYE_FIELDS = [
    { id: 'deye_high_v', label: 'Deye: напруга високого струму заряду (В)', step: '0.5', min: 150, max: 260, def: 210.0 },
    { id: 'deye_low_v', label: 'Deye: напруга зниженого струму заряду (В)', step: '0.5', min: 140, max: 250, def: 195.0 },
    { id: 'deye_max_charge_a', label: 'Deye: високий струм заряду (А)', step: '1', min: 0, max: 190, def: 40 },
    { id: 'deye_min_charge_a', label: 'Deye: низький струм заряду (А)', step: '1', min: 0, max: 190, def: 10 },
    { id: 'deye_max_charge_soc', label: 'Deye: макс. SOC для авто-струму, % (100 = завжди)', step: '1', min: 50, max: 100, def: 94, fullWidth: true }
  ];

  function injectDeyeSettingsUI() {
    const grid = document.querySelector('.voltage-grid');
    if (!grid || document.getElementById('deye_high_v')) return;

    DEYE_FIELDS.forEach(f => {
      const wrap = document.createElement('div');
      wrap.className = 'voltage-field deye-only-field';
      if (f.fullWidth) wrap.style.gridColumn = 'span 2';
      wrap.innerHTML = `<label for="${f.id}">${f.label}</label>` +
        `<input class="num-input" type="number" id="${f.id}" step="${f.step}" min="${f.min}" max="${f.max}" value="${f.def}">`;
      grid.appendChild(wrap);
    });

    if (window.__deyeDisabled) {
      document.querySelectorAll('.deye-only-field').forEach(el => {
        el.style.display = 'none';
      });
    }
  }

  function syncDeyeFields(cfg) {
    if (!cfg) return;
    DEYE_FIELDS.forEach(f => {
      const inp = document.getElementById(f.id);
      if (inp && document.activeElement !== inp && cfg[f.id] !== undefined) {
        inp.value = cfg[f.id];
      }
    });
  }

  function ensureDeyeBadge() {
    const cards = document.querySelectorAll('.card');
    let deyeCard = null;
    cards.forEach(c => {
      const lbl = c.querySelector('.deye-header .label');
      if (lbl && lbl.textContent.toLowerCase().includes('deye')) {
        deyeCard = c;
      }
    });
    if (!deyeCard) return null;
    const badgeGroup = deyeCard.querySelector('.badge-group');
    if (!badgeGroup) return null;

    let badge = document.getElementById('deye-charge-limit-badge');
    if (!badge) {
      badge = document.createElement('span');
      badge.id = 'deye-charge-limit-badge';
      badge.className = 'deye-badge';
      badge.style.display = 'none';
      badgeGroup.insertBefore(badge, badgeGroup.firstChild);
    }
    return badge;
  }

  function updateDeyeLimitBadge(data) {
    const badge = ensureDeyeBadge();
    if (!badge || !data || !data.deye) return;
    const d = data.deye;
    const lim = d.grid_charge_limit_a;
    if (lim !== undefined && lim !== null && d.online) {
      const vBat = Number(d.bat_v || 52.0);
      const kw = ((Number(lim) * vBat) / 1000).toFixed(2);
      badge.textContent = `Ліміт: ${lim} А (~${kw} кВт)`;
      badge.style.display = 'inline-block';
      const auto = d.automation || {};
      if (auto.reduced) {
        badge.className = 'auto-badge paused';
      } else {
        badge.className = 'deye-badge';
      }
    } else {
      badge.style.display = 'none';
    }
  }

  const origFetch = window.fetch;
  window.fetch = async function(resource, init) {
    const url = typeof resource === 'string' ? resource : (resource && resource.url) || '';
    if (url.includes('/api/voltage-settings') && init && init.method === 'POST' && init.body) {
      try {
        const bodyObj = JSON.parse(init.body);
        DEYE_FIELDS.forEach(f => {
          const inp = document.getElementById(f.id);
          if (inp && inp.value !== '') {
            bodyObj[f.id] = Number(inp.value);
          }
        });
        init = Object.assign({}, init, { body: JSON.stringify(bodyObj) });
      } catch (e) {}
    }

    const res = await origFetch.apply(this, arguments);

    if (url.includes('/api/data') || url.includes('/api/voltage-settings') || url.includes('/api/settings/auth')) {
      try {
        const clone = res.clone();
        const json = await clone.json();
        injectDeyeSettingsUI();
        const cfg = json.voltage_settings || json.settings || (json.data && json.data.voltage_settings);
        if (cfg) syncDeyeFields(cfg);
        if (json.deye !== undefined) {
          window.__deyeDisabled = json.deye_enabled === false;
          updateDeyeLimitBadge(json);
        }
      } catch (e) {}
    }
    return res;
  };

  document.addEventListener('DOMContentLoaded', () => {
    injectDeyeSettingsUI();
    ensureDeyeBadge();
  });
})();

/* === DEYE_AUTO_CHARGE_UI_FINAL === */
(function() {
  if (window.__deyeAutoUiFinal) return;
  window.__deyeAutoUiFinal = true;

  function injectDeyeFields() {
    if (window.__deyeDisabled || document.getElementById("deyeAutoSection")) return;
    const ref = document.getElementById("pwLowBatPct") || document.querySelector("[name='pw_low_bat_pct']");
    if (!ref) return;
    const row = ref.closest(".voltage-grid") || ref.parentElement?.parentElement;
    if (!row || !row.parentElement) return;
    const div = document.createElement("div");
    div.id = "deyeAutoSection";
    div.innerHTML = `<div class="settings-divider" style="margin:10px 0 6px;font-size:11px;letter-spacing:.06em;color:#9ca3af;text-transform:uppercase;">Автоматика струму заряду Deye</div>
      <div class="voltage-grid" style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px;">
        <div class="voltage-field"><label style="display:block;font-size:12px;color:#9ca3af;margin-bottom:3px;">Напруга високого струму Deye (В)</label><input type="number" step="0.5" id="deyeHighV" class="num-input" value="210"></div>
        <div class="voltage-field"><label style="display:block;font-size:12px;color:#9ca3af;margin-bottom:3px;">Напруга зниженого струму Deye (В)</label><input type="number" step="0.5" id="deyeLowV" class="num-input" value="195"></div>
        <div class="voltage-field"><label style="display:block;font-size:12px;color:#9ca3af;margin-bottom:3px;">Високий струм заряду Deye (А)</label><input type="number" step="1" min="0" max="185" id="deyeMaxChargeA" class="num-input" value="40"></div>
        <div class="voltage-field"><label style="display:block;font-size:12px;color:#9ca3af;margin-bottom:3px;">Знижений струм заряду Deye (А)</label><input type="number" step="1" min="0" max="185" id="deyeMinChargeA" class="num-input" value="10"></div>
        <div class="voltage-field" style="grid-column:span 2;"><label style="display:block;font-size:12px;color:#9ca3af;margin-bottom:3px;">Deye: макс. SOC для авто-струму, % (100 = завжди)</label><input type="number" step="1" min="50" max="100" id="deyeMaxChargeSoc" class="num-input" value="94"></div>
      </div>`;
    row.parentElement.insertBefore(div, row);
  }

  const origFetch = window.fetch;
  window.fetch = async function(url, opts) {
    const u = typeof url === "string" ? url : (url && url.url) || "";
    if (u.includes("/api/voltage-settings") && opts && opts.method === "POST" && opts.body) {
      try {
        const b = JSON.parse(opts.body);
        const ids = {deyeHighV:"deye_high_v", deyeLowV:"deye_low_v", deyeMaxChargeA:"deye_max_charge_a", deyeMinChargeA:"deye_min_charge_a", deyeMaxChargeSoc:"deye_max_charge_soc"};
        for (const [id, k] of Object.entries(ids)) { const el = document.getElementById(id); if (el) b[k] = Number(el.value); }
        opts = Object.assign({}, opts, { body: JSON.stringify(b) });
      } catch (e) {}
    }
    const r = await origFetch.apply(this, [url, opts]);
    if (u.includes("/api/data") || u.includes("/api/settings/auth")) {
      r.clone().json().then(d => {
        if (d && d.voltage_settings) {
          injectDeyeFields();
          const m = {deyeHighV:d.voltage_settings.deye_high_v, deyeLowV:d.voltage_settings.deye_low_v, deyeMaxChargeA:d.voltage_settings.deye_max_charge_a, deyeMinChargeA:d.voltage_settings.deye_min_charge_a, deyeMaxChargeSoc:d.voltage_settings.deye_max_charge_soc};
          for (const [id, v] of Object.entries(m)) { const el = document.getElementById(id); if (el && v != null && document.activeElement !== el) el.value = v; }
        }
        if (d && d.deye && d.deye.grid_charge_limit_a != null) {
          let bg = document.getElementById("deyeChargeLimitBadge");
          if (!bg) {
            const h = Array.from(document.querySelectorAll(".card-header, .panel-header, h2, h3")).find(x => x.textContent && x.textContent.toUpperCase().includes("DEYE"));
            if (h) { bg = document.createElement("span"); bg.id = "deyeChargeLimitBadge"; bg.style.cssText = "margin-left:8px;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;background:rgba(59,130,246,0.18);color:#60a5fa;border:1px solid rgba(59,130,246,0.35);"; h.appendChild(bg); }
          }
          if (bg) bg.textContent = `Ліміт: ${d.deye.grid_charge_limit_a} А (~${((d.deye.grid_charge_limit_a * (d.deye.battery_v || 53)) / 1000).toFixed(2)} кВт)`;
        }
      }).catch(() => {});
    }
    return r;
  };
  document.addEventListener("DOMContentLoaded", injectDeyeFields);
  setInterval(injectDeyeFields, 1000);
})();

/* === DISCHARGE_REPORT_UI === */
(function() {
  if (window.__dischargeReportUiV2) return;
  window.__dischargeReportUiV2 = true;

  function injectField() {
    if (document.getElementById("dischargeReportMin")) return;
    const labels = Array.from(document.querySelectorAll("label"));
    const pwLbl = labels.find(l => l.textContent && l.textContent.includes("Поріг сповіщення про низький заряд Powerwall"));
    if (!pwLbl) return;
    const fieldBox = pwLbl.parentElement;
    const grid = fieldBox && fieldBox.parentElement;
    if (!grid) return;

    const cell = document.createElement("div");
    cell.className = fieldBox.className || "voltage-field";
    cell.innerHTML = `<label style="display:block;font-size:12px;color:#9ca3af;margin-bottom:3px;">Звіт при розряді АКБ, хв (0 = вимк.)</label><input type="number" step="5" min="0" max="720" id="dischargeReportMin" class="num-input" value="30">`;
    grid.appendChild(cell);
  }

  const origFetch = window.fetch;
  window.fetch = async function(url, opts) {
    const u = typeof url === "string" ? url : (url && url.url) || "";
    if (u.includes("/api/voltage-settings") && opts && opts.method === "POST" && opts.body) {
      try {
        const b = JSON.parse(opts.body);
        const el = document.getElementById("dischargeReportMin");
        if (el) b.discharge_report_interval_min = parseInt(el.value || "0", 10);
        opts = Object.assign({}, opts, { body: JSON.stringify(b) });
      } catch (e) {}
    }
    const r = await origFetch.apply(this, [url, opts]);
    if (u.includes("/api/data") || u.includes("/api/settings/auth")) {
      r.clone().json().then(d => {
        if (d && d.voltage_settings) {
          injectField();
          const el = document.getElementById("dischargeReportMin");
          if (el && d.voltage_settings.discharge_report_interval_min != null && document.activeElement !== el) {
            el.value = d.voltage_settings.discharge_report_interval_min;
          }
        }
      }).catch(() => {});
    }
    return r;
  };

  document.addEventListener("DOMContentLoaded", injectField);
  setInterval(injectField, 800);
})();

/* === SETTINGS_3COL_LAYOUT === */
(function() {
  if (window.__settings3ColInit) return;
  window.__settings3ColInit = true;

  function arrangeSettings3Col() {
    const modal = document.querySelector(".modal-dialog.modal-wide") || document.querySelector(".modal-dialog");
    if (!modal) return;
    modal.style.maxWidth = "980px";
    modal.style.width = "95vw";

    const dividers = Array.from(modal.querySelectorAll(".settings-divider, h3, h4, div")).filter(
      el => el.children.length === 0 && el.textContent && el.textContent.trim().toUpperCase() === "СПОВІЩЕННЯ TELEGRAM"
    );
    const tgDiv = dividers[0];
    if (!tgDiv || document.getElementById("settingsRightCol")) return;

    const container = tgDiv.parentElement;
    if (!container) return;

    const autoDiv = Array.from(container.children).find(
      el => el.textContent && el.textContent.toUpperCase().includes("ПАРАМЕТРИ АВТОМАТИЗАЦІЇ")
    );
    if (!autoDiv) return;

    // Збираємо всі елементи від "ПАРАМЕТРИ АВТОМАТИЗАЦІЇ" до "СПОВІЩЕННЯ TELEGRAM" у ліву частину (2 колонки)
    const leftNodes = [];
    let cur = autoDiv;
    while (cur && cur !== tgDiv) {
      leftNodes.push(cur);
      cur = cur.nextElementSibling;
    }

    // Збираємо всі елементи від "СПОВІЩЕННЯ TELEGRAM" до кнопки "Зберегти параметри" у праву (3-тю) колонку
    const rightNodes = [];
    cur = tgDiv;
    while (cur) {
      if (cur.querySelector && cur.querySelector("#saveVoltageSettingsBtn, .save-btn") || (cur.id === "saveVoltageSettingsBtn")) {
        break;
      }
      rightNodes.push(cur);
      cur = cur.nextElementSibling;
    }

    if (!leftNodes.length || !rightNodes.length) return;

    const wrapper = document.createElement("div");
    wrapper.id = "settings3ColGrid";
    wrapper.style.cssText = "display:grid;grid-template-columns:2fr 1fr;gap:18px;align-items:start;margin-top:8px;";

    const leftCol = document.createElement("div");
    leftCol.id = "settingsLeftCol";

    const rightCol = document.createElement("div");
    rightCol.id = "settingsRightCol";
    rightCol.style.cssText = "border-left:1px solid rgba(255,255,255,0.1);padding-left:16px;";

    container.insertBefore(wrapper, leftNodes[0]);
    leftNodes.forEach(n => leftCol.appendChild(n));
    rightNodes.forEach(n => rightCol.appendChild(n));

    // У правій колонці поля ставимо одне під одним для охайної 3-ї колонки
    rightCol.querySelectorAll(".voltage-grid").forEach(g => {
      g.style.display = "grid";
      g.style.gridTemplateColumns = "1fr";
      g.style.gap = "8px";
    });

    wrapper.appendChild(leftCol);
    const testBtns = Array.from(rightCol.querySelectorAll("button")).filter(b => b.id !== "voltageSaveBtn");
    const saveBtn = rightCol.querySelector("#voltageSaveBtn") || container.querySelector("#voltageSaveBtn");
    const oldFooter = testBtns[0] && testBtns[0].parentElement;

    if (testBtns.length) {
      const testGrid = document.createElement("div");
      testGrid.style.cssText = "display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:14px;width:100%;";
      testBtns.forEach(b => {
        b.style.width = "100%";
        b.style.margin = "0";
        b.style.justifyContent = "center";
        b.style.textAlign = "center";
        testGrid.appendChild(b);
      });
      rightCol.appendChild(testGrid);
    }

    if (saveBtn) {
      const saveRow = document.createElement("div");
      saveRow.style.cssText = "display:flex;justify-content:flex-end;margin-top:16px;width:100%;";
      saveBtn.style.width = "100%";
      saveRow.appendChild(saveBtn);
      rightCol.appendChild(saveRow);
    }

    if (oldFooter && oldFooter !== rightCol && oldFooter.children.length === 0) {
      oldFooter.remove();
    }

    wrapper.appendChild(rightCol);
  }

  document.addEventListener("DOMContentLoaded", arrangeSettings3Col);
  setInterval(arrangeSettings3Col, 500);
})();
