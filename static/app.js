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

        document.getElementById('reserveVal').textContent = 'Резерв: ' + payload.reserve + '%';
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
            document.getElementById('deyeBatVVal').textContent = payload.deye.bat_v + ' В';
            document.getElementById('deyeSocBar').style.width = payload.deye.soc_num + '%';

            document.getElementById('deyeBatWVal').textContent = payload.deye.bat_w + ' Вт';
            const deyeBatStatusEl = document.getElementById('deyeBatStatus');
            deyeBatStatusEl.textContent = payload.deye.bat_status;
            deyeBatStatusEl.className = 'deye-box-sub ' + payload.deye.bat_class;

            document.getElementById('deyeGridVVal').textContent = payload.deye.grid_v + ' В';
            document.getElementById('deyeGridWVal').textContent = payload.deye.grid_w + ' Вт';
            document.getElementById('deyeLoadWVal').textContent = payload.deye.load_w + ' Вт';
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
