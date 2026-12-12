/**
 * TRUMPA Offline Text-to-Speech module.
 *
 * Drives the composer (live counters, preview) and the announcement library
 * (generate, play, queue, schedule). Every request stays on the device; the
 * global fetch wrapper in main.js attaches the CSRF token automatically.
 */
document.addEventListener('DOMContentLoaded', function () {

    // ---------------------------------------------------------------- toast
    function notify(message, level) {
        const main = document.querySelector('main.container-fluid');
        if (!main) return;

        const alert = document.createElement('div');
        alert.className = 'alert alert-' + (level || 'info') +
            ' alert-dismissible fade show d-flex align-items-center justify-content-between mb-4';
        alert.innerHTML =
            '<div><i class="fas fa-info-circle me-2"></i><span></span></div>' +
            '<button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button>';
        alert.querySelector('span').textContent = message;

        main.prepend(alert);
        setTimeout(function () {
            alert.style.opacity = '0';
            setTimeout(function () { alert.remove(); }, 300);
        }, 6000);
    }

    function busy(button, isBusy, originalHtml) {
        if (isBusy) {
            button.dataset.originalHtml = button.innerHTML;
            button.disabled = true;
            button.innerHTML = '<i class="fas fa-circle-notch fa-spin"></i>';
        } else {
            button.disabled = false;
            button.innerHTML = originalHtml || button.dataset.originalHtml || button.innerHTML;
        }
    }

    async function postJson(url, payload) {
        const options = { method: 'POST', headers: { 'Content-Type': 'application/json' } };
        if (payload !== undefined) options.body = JSON.stringify(payload);

        const response = await fetch(url, options);
        let data = {};
        try {
            data = await response.json();
        } catch (err) {
            data = { success: false, message: 'Server returned an unreadable response.' };
        }
        return data;
    }

    // ------------------------------------------------------------ composer
    const textArea = document.getElementById('tts-text');
    const charCount = document.getElementById('tts-char-count');

    if (textArea && charCount) {
        const updateCount = function () {
            charCount.textContent = textArea.value.length;
        };
        textArea.addEventListener('input', updateCount);
        updateCount();
    }

    // Live slider readouts, in the composer and in every edit modal.
    function bindSlider(input, output, format) {
        if (!input || !output) return;
        const render = function () { output.textContent = format(input.value); };
        input.addEventListener('input', render);
        render();
    }

    const rateFormat = function (v) { return parseFloat(v).toFixed(2); };
    const volumeFormat = function (v) { return String(parseInt(v, 10)); };

    bindSlider(
        document.getElementById('tts-rate'),
        document.getElementById('tts-rate-value'),
        rateFormat
    );
    bindSlider(
        document.getElementById('tts-volume'),
        document.getElementById('tts-volume-value'),
        volumeFormat
    );

    document.querySelectorAll('.tts-rate-input').forEach(function (input) {
        bindSlider(input, input.closest('div').querySelector('.tts-rate-out'), rateFormat);
    });
    document.querySelectorAll('.tts-volume-input').forEach(function (input) {
        bindSlider(input, input.closest('div').querySelector('.tts-volume-out'), volumeFormat);
    });

    // Selecting a specific voice model implies its gender.
    const voiceSelect = document.getElementById('tts-voice');
    const genderSelect = document.getElementById('tts-gender');
    if (voiceSelect && genderSelect) {
        voiceSelect.addEventListener('change', function () {
            const option = voiceSelect.options[voiceSelect.selectedIndex];
            const gender = option ? option.dataset.gender : '';
            if (gender) genderSelect.value = gender;
        });
    }

    // ------------------------------------------------------------- preview
    const previewBtn = document.getElementById('tts-preview-btn');
    if (previewBtn) {
        previewBtn.addEventListener('click', async function () {
            const text = (textArea.value || '').trim();
            if (!text) {
                notify('Enter the announcement text before previewing.', 'warning');
                textArea.focus();
                return;
            }

            const original = previewBtn.innerHTML;
            busy(previewBtn, true);

            const data = await postJson('/api/tts/preview', {
                announcement_text: text,
                voice_model: voiceSelect ? voiceSelect.value : '',
                gender: genderSelect ? genderSelect.value : 'Neutral',
                speech_rate: document.getElementById('tts-rate').value,
                volume: document.getElementById('tts-volume').value
            });

            busy(previewBtn, false, original);

            if (!data.success) {
                notify(data.message || 'Preview generation failed.', 'danger');
                return;
            }

            const box = document.getElementById('tts-preview-box');
            const playerBox = document.getElementById('tts-preview-player');
            const label = document.getElementById('tts-preview-label');

            label.textContent = data.voice + ' · ' + data.engine + ' · ' + data.duration + 's';
            // Play the preview on the PA speakers (grey player shows progress / stops it)
            const previewFile = decodeURIComponent((data.audio_url || '').split('/').pop());
            playerBox.innerHTML = window.paMiniPlayerHtml(previewFile, data.duration);
            box.classList.remove('d-none');
            window.paMiniPlay(playerBox.querySelector('.pa-mini'));

            if (data.warning) notify(data.warning, 'warning');
        });
    }

    // ------------------------------------------------------------ generate
    document.querySelectorAll('.btn-tts-generate').forEach(function (button) {
        button.addEventListener('click', async function () {
            const id = button.dataset.ttsId;
            const original = button.innerHTML;
            busy(button, true);

            const data = await postJson('/api/tts/generate/' + id);
            busy(button, false, original);

            if (!data.success) {
                notify(data.message || 'Audio generation failed.', 'danger');
                return;
            }

            notify(data.message, 'success');
            if (data.warning) notify(data.warning, 'warning');

            // Reload so the row's status, duration, and enabled actions refresh.
            setTimeout(function () { window.location.reload(); }, 900);
        });
    });

    // -------------------------------------------------------- play / queue
    document.querySelectorAll('.btn-tts-play').forEach(function (button) {
        button.addEventListener('click', async function () {
            const data = await postJson('/api/tts/play/' + button.dataset.ttsId);
            notify(data.message || 'Playback request sent.', data.success ? 'success' : 'danger');
        });
    });

    document.querySelectorAll('.btn-tts-queue').forEach(function (button) {
        button.addEventListener('click', async function () {
            const data = await postJson('/api/tts/queue/' + button.dataset.ttsId);
            notify(data.message || 'Queue request sent.', data.success ? 'success' : 'danger');
        });
    });

    // ------------------------------------------------------------ schedule
    document.querySelectorAll('.tts-schedule-form').forEach(function (form) {
        const repeatSelect = form.querySelector('.tts-repeat-select');
        const onceField = form.querySelector('.tts-field-once');
        const weeklyField = form.querySelector('.tts-field-weekly');

        const hiddenDate = form.querySelector('input[name="schedule_date"]');

        function toggleFields() {
            const repeat = repeatSelect.value;
            onceField.classList.toggle('d-none', repeat !== 'Once');
            weeklyField.classList.toggle('d-none', repeat !== 'Weekly');
        }

        repeatSelect.addEventListener('change', toggleFields);
        toggleFields();

        // Collapse whichever date control is relevant into the submitted field.
        form.addEventListener('submit', function () {
            const repeat = repeatSelect.value;
            if (repeat === 'Once') {
                hiddenDate.value = form.querySelector('input[name="schedule_date_once"]').value;
            } else if (repeat === 'Weekly') {
                hiddenDate.value = form.querySelector('select[name="schedule_date_weekly"]').value;
            } else {
                hiddenDate.value = '';
            }
        });
    });
});
