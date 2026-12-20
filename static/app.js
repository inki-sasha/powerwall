const initialHistory = window.INITIAL_HISTORY || [];
let currentRange = '2h';
let sliderTouched = false;
let voltageInputsTouched = false;
let verifiedSettingsPassword = '';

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
                tension: 0.2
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
                tension: 0.2
            },
            {
                label: 'Deye навант.',
                data: initialHistory.map(i => i.deye_load !== undefined ? i.deye_load : null),
                borderColor: '#ab47bc',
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
                tension: 0.2
            },
            {
                label: 'Батарея PW',
                data: initialHistory.map(i => i.battery),
                borderColor: '#42a5f5',
                borderWidth: 1.5,
                pointRadius: 0,
                tension: 0.2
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

const settingsModal = document.getElementById('settingsModal');
const settingsAuthSection = document.getElementById('settingsAuthSection');
const settingsControlsSection = document.getElementById('settingsControlsSection');
const settingsPasswordInput = document.getElementById('settingsPasswordInput');
const authFeedback = document.getElementById('authFeedback');

const reserveSlider = document.getElementById('reserveSlider');
const reserveSliderLabel = document.getElementById('reserveSliderLabel');
const reserveFeedback = document.getElementById('reserveFeedback');

const minReservePctInput = document.getElementById('minReservePctInput');
const maxReservePctInput = document.getElementById('maxReservePctInput');
const chargeStopVInput = document.getElementById('chargeStopVInput');
const chargeStartVInput = document.getElementById('chargeStartVInput');
const offgridEnterVInput = document.getElementById('offgridEnterVInput');
const offgridExitVInput = document.getElementById('offgridExitVInput');
const pwLowBatPctInput = document.getElementById('pwLowBatPctInput');
const deyeLowBatPctInput = document.getElementById('deyeLowBatPctInput');
const voltageFeedback = document.getElementById('voltageFeedback');

[
    minReservePctInput,
    maxReservePctInput,
    chargeStopVInput,
    chargeStartVInput,
    offgridEnterVInput,
    offgridExitVInput,
    pwLowBatPctInput,
    deyeLowBatPctInput
].forEach((el) => {
    if (el) {
        el.addEventListener('input', () => {
            voltageInputsTouched = true;
        });
    }
});

function populateVoltageInputs(vs) {
    if (!vs) return;
    if (minReservePctInput && vs.min_reserve_pct !== undefined) minReservePctInput.value = vs.min_reserve_pct;
    if (maxReservePctInput && vs.max_reserve_pct !== undefined) maxReservePctInput.value = vs.max_reserve_pct;
    if (chargeStopVInput && vs.charge_stop_v !== undefined) chargeStopVInput.value = vs.charge_stop_v;
    if (chargeStartVInput && vs.charge_start_v !== undefined) chargeStartVInput.value = vs.charge_start_v;
    if (offgridEnterVInput && vs.offgrid_enter_v !== undefined) offgridEnterVInput.value = vs.offgrid_enter_v;
    if (offgridExitVInput && vs.offgrid_exit_v !== undefined) offgridExitVInput.value = vs.offgrid_exit_v;
    if (pwLowBatPctInput && vs.pw_low_bat_pct !== undefined) pwLowBatPctInput.value = vs.pw_low_bat_pct;
    if (deyeLowBatPctInput && vs.deye_low_bat_pct !== undefined) deyeLowBatPctInput.value = vs.deye_low_bat_pct;
}

function lockSettingsModal() {
    verifiedSettingsPassword = '';
    if (settingsControlsSection) settingsControlsSection.classList.add('hidden');
    if (settingsAuthSection) settingsAuthSection.classList.remove('hidden');
}

function openSettingsModal() {
    if (!settingsModal) return;
    sliderTouched = false;
    voltageInputsTouched = false;
    verifiedSettingsPassword = '';
    if (settingsPasswordInput) settingsPasswordInput.value = '';
    if (authFeedback) authFeedback.classList.add('hidden');
    if (reserveFeedback) reserveFeedback.classList.add('hidden');
    if (voltageFeedback) voltageFeedback.classList.add('hidden');
    lockSettingsModal();

    settingsModal.classList.remove('hidden');
    if (settingsPasswordInput) {
        setTimeout(() => settingsPasswordInput.focus(), 50);
    }
}

function closeSettingsModal() {
    if (!settingsModal) return;
    sliderTouched = false;
    voltageInputsTouched = false;
    verifiedSettingsPassword = '';
    if (settingsPasswordInput) settingsPasswordInput.value = '';
    settingsModal.classList.add('hidden');
}

function handleBackdropClick(event) {
    if (event.target === settingsModal) {
        closeSettingsModal();
    }
}

document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && settingsModal && !settingsModal.classList.contains('hidden')) {
        closeSettingsModal();
    }
});

async function submitSettingsAuth(event) {
    event.preventDefault();
    const pwd = settingsPasswordInput ? settingsPasswordInput.value : '';
    const btn = document.getElementById('unlockSettingsBtn');
    if (!pwd) return;

    btn.disabled = true;
    btn.textContent = '...';

    try {
        const res = await fetch('/api/auth-settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ password: pwd })
        });
        const data = await res.json();
        if (res.ok && data.ok) {
            verifiedSettingsPassword = pwd;
            authFeedback.classList.add('hidden');
            settingsAuthSection.classList.add('hidden');
            settingsControlsSection.classList.remove('hidden');
        } else {
            authFeedback.textContent = data.message || 'Невірний пароль';
            authFeedback.className = 'reserve-feedback err';
            settingsPasswordInput.select();
        }
    } catch (err) {
        authFeedback.textContent = 'Помилка мережі: ' + err.message;
        authFeedback.className = 'reserve-feedback err';
    } finally {
        btn.disabled = false;
        btn.textContent = 'Увійти';
    }
}

if (reserveSlider) {
    reserveSlider.addEventListener('input', () => {
        sliderTouched = true;
        reserveSliderLabel.textContent = reserveSlider.value + '%';
    });
}

function setReservePreset(val) {
    if (!reserveSlider) return;
    sliderTouched = true;
    reserveSlider.value = val;
    reserveSliderLabel.textContent = val + '%';
}

function showFeedback(el, text, isOk) {
    if (!el) return;
    el.textContent = text;
    el.className = 'reserve-feedback ' + (isOk ? 'ok' : 'err');
    setTimeout(() => {
        el.classList.add('hidden');
    }, 5000);
}

async function applyReserve() {
    if (!reserveSlider) return;
    const btn = document.getElementById('applyReserveBtn');
    const targetVal = Number(reserveSlider.value);

    btn.disabled = true;
    btn.textContent = '...';

    try {
        const res = await fetch('/api/reserve', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                reserve: targetVal,
                password: verifiedSettingsPassword
            })
        });
        const data = await res.json();
        if (res.status === 401) {
            lockSettingsModal();
            authFeedback.textContent = data.message || 'Потрібно повторно ввести пароль';
            authFeedback.className = 'reserve-feedback err';
            return;
        }
        if (res.ok && data.ok) {
            sliderTouched = false;
            showFeedback(reserveFeedback, data.message || 'Резерв оновлено', true);
            fetchDashboardData();
        } else {
            showFeedback(reserveFeedback, data.message || 'Помилка зміни резерву', false);
        }
    } catch (err) {
        showFeedback(reserveFeedback, 'Помилка мережі: ' + err.message, false);
    } finally {
        btn.disabled = false;
        btn.textContent = 'Задати';
    }
}

async function saveVoltageSettings(event) {
    event.preventDefault();
    const btn = document.getElementById('saveVoltageBtn');

    const settingsPayload = {
        min_reserve_pct: Number(minReservePctInput.value),
        max_reserve_pct: Number(maxReservePctInput.value),
        charge_stop_v: Number(chargeStopVInput.value),
        charge_start_v: Number(chargeStartVInput.value),
        offgrid_enter_v: Number(offgridEnterVInput.value),
        offgrid_exit_v: Number(offgridExitVInput.value),
        pw_low_bat_pct: Number(pwLowBatPctInput.value),
        deye_low_bat_pct: Number(deyeLowBatPctInput.value)
    };

    btn.disabled = true;
    btn.textContent = '...';

    try {
        const res = await fetch('/api/voltage-settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                password: verifiedSettingsPassword,
                settings: settingsPayload
            })
        });
        const data = await res.json();
        if (res.status === 401) {
            lockSettingsModal();
            authFeedback.textContent = data.message || 'Потрібно повторно ввести пароль';
            authFeedback.className = 'reserve-feedback err';
            return;
        }
        if (res.ok && data.ok) {
            voltageInputsTouched = false;
            if (data.settings) populateVoltageInputs(data.settings);
            showFeedback(voltageFeedback, data.message || 'Параметри збережено', true);
        } else {
            showFeedback(voltageFeedback, data.message || 'Помилка збереження', false);
        }
    } catch (err) {
        showFeedback(voltageFeedback, 'Помилка мережі: ' + err.message, false);
    } finally {
        btn.disabled = false;
        btn.textContent = 'Зберегти параметри';
    }
}

const TEST_ALERT_BUTTONS = {
    powerwall: { id: 'testPwAlertBtn', label: 'Тест АКБ PW' },
    deye: { id: 'testDeyeAlertBtn', label: 'Тест АКБ Deye' },
    pw_comm: { id: 'testPwCommBtn', label: "Тест зв'язку PW" },
    deye_comm: { id: 'testDeyeCommBtn', label: "Тест зв'язку Deye" }
};

async function sendTestAlert(target) {
    const meta = TEST_ALERT_BUTTONS[target];
    const btn = meta ? document.getElementById(meta.id) : null;

    if (btn) {
        btn.disabled = true;
        btn.textContent = '...';
    }

    try {
        const res = await fetch('/api/test-alert', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                password: verifiedSettingsPassword,
                target: target
            })
        });
        const data = await res.json();
        if (res.status === 401) {
            lockSettingsModal();
            authFeedback.textContent = data.message || 'Потрібно повторно ввести пароль';
            authFeedback.className = 'reserve-feedback err';
            return;
        }
        if (res.ok && data.ok) {
            showFeedback(voltageFeedback, data.message || 'Тестове сповіщення надіслано', true);
        } else {
            showFeedback(voltageFeedback, data.message || 'Помилка відправки', false);
        }
    } catch (err) {
        showFeedback(voltageFeedback, 'Помилка мережі: ' + err.message, false);
    } finally {
        if (btn && meta) {
            btn.disabled = false;
            btn.textContent = meta.label;
        }
    }
}

function setRange(rangeKey) {
    currentRange = rangeKey;
    document.querySelectorAll('.range-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.range === rangeKey);
    });
    fetchDashboardData();
}

function updateAutomationBadge(autoState) {
    const autoBadge = document.getElementById('pwAutoBadge');
    if (!autoBadge) return;

    if (autoState && autoState.forced_offgrid) {
        autoBadge.textContent = 'Автоматика: Off-Grid';
        autoBadge.title = 'Резерв знижено до мінімуму через низьку напругу L1 (робота від батареї)';
        autoBadge.className = 'auto-badge offgrid';
    } else if (autoState && autoState.charge_paused) {
        autoBadge.textContent = 'Автоматика: заряд стоп';
        autoBadge.title = 'Заряд призупинено (резерв = заряд - 1%) через просідання напруги L1';
        autoBadge.className = 'auto-badge paused';
    } else {
        autoBadge.className = 'auto-badge hidden';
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

        updateAutomationBadge(payload.automation);

        const pwBadge = document.getElementById('pwBadge');
        pwBadge.textContent = payload.pw_online ? 'Онлайн' : 'Офлайн';
        pwBadge.className = 'sys-badge' + (payload.pw_online ? '' : ' offline');

        document.getElementById('levelVal').textContent = payload.level + '%';
        document.getElementById('reserveVal').textContent = 'Резерв: ' + payload.reserve + '%';
        document.getElementById('levelBar').style.width = payload.level_num + '%';

        if (!sliderTouched && reserveSlider && payload.reserve !== '—') {
            reserveSlider.value = payload.reserve_num;
            reserveSliderLabel.textContent = payload.reserve + '%';
        }

        if (!voltageInputsTouched && payload.voltage_settings) {
            populateVoltageInputs(payload.voltage_settings);
        }

        document.getElementById('batVal').textContent = payload.bat_kw + ' кВт';
        const batStatusEl = document.getElementById('batStatus');
        batStatusEl.textContent = payload.bat_status;
        batStatusEl.className = 'sys-box-sub ' + payload.bat_class;

        document.getElementById('siteVal').textContent = payload.site_kw + ' кВт';
        const siteStatusEl = document.getElementById('siteStatus');
        siteStatusEl.textContent = payload.site_status;
        siteStatusEl.className = 'sys-box-sub ' + payload.site_class;

        document.getElementById('loadVal').textContent = payload.load_kw + ' кВт';

        if (payload.deye) {
            const deyeBadge = document.getElementById('deyeBadge');
            deyeBadge.textContent = payload.deye.online ? 'Онлайн' : 'Офлайн';
            deyeBadge.className = 'sys-badge' + (payload.deye.online ? '' : ' offline');

            document.getElementById('deyeSocVal').textContent = payload.deye.soc + '%';
            document.getElementById('deyeBatVVal').textContent = payload.deye.bat_v + ' В';
            document.getElementById('deyeSocBar').style.width = payload.deye.soc_num + '%';

            document.getElementById('deyeBatWVal').textContent = payload.deye.bat_w + ' Вт';
            const deyeBatStatusEl = document.getElementById('deyeBatStatus');
            deyeBatStatusEl.textContent = payload.deye.bat_status;
            deyeBatStatusEl.className = 'sys-box-sub ' + payload.deye.bat_class;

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
        powerChart.data.datasets[1].data = hist.map(i => i.deye_load !== undefined ? i.deye_load : null);
        powerChart.data.datasets[2].data = hist.map(i => i.site);
        powerChart.data.datasets[3].data = hist.map(i => i.battery);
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
