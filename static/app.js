        const byId = id => document.getElementById(id);
        // Interface strings come from static/locales (see static/i18n.js).
        const t = (key, params) => window.VietSubI18n?.t(key, params) ?? key;
        const apiToken = () => document.querySelector('meta[name="api-token"]').content;
        const appVersion = document.querySelector('meta[name="app-version"]').content;
        const steps = ['resolve', 'download', 'ocr', 'translate', 'done'];
        const statusLabels = { queued: t('app.dang_cho'), running: t('app.dang_chay'), success: t('app.hoan_tat'), error: t('app.loi'), cancelled: t('app.da_huy') };
        const stepIndex = { resolve: 0, download: 1, ocr: 2, translate: 3, done: 4 };
        let currentPreview = null;
        let previewRequestId = 0;
        let autoProjectName = '';
        let healthReadiness = {local: false, douyin: false, sources: {}};
        const sourceLabels = {douyin: 'Douyin', kuaishou: 'Kuaishou', xiaohongshu: 'Xiaohongshu', bilibili: 'Bilibili', tiktok: 'TikTok', youtube: 'YouTube', local: t('app.video_tren_may')};
        let sourceSessionSites = [];
        let sourceCookiesSet = {};
        let downloadWatchTimer = null;
        let crop = { crop_x: 0, crop_y: 0, crop_width: 1, crop_height: 1 };
        let dragState = null;
        let queueJobs = [];
        let queueRevision = -1;
        // The queue is shown one page at a time; the totals describe the whole queue.
        const QUEUE_PAGE_SIZE = 50;
        let queuePage = 0;
        let queueTotal = 0;
        let queueCounts = {};
        let queuedSourceTypes = [];
        // Search and filters run on the server: queueJobs only ever holds the matching jobs of the current page.
        const queueFilter = {text: '', status: '', source: ''};
        let queueMatched = 0;
        let queueSourceCounts = {};
        let queueRunningJobId = '';
        let queueReloadPending = false;
        let queueSearchTimer = null;
        // Live updates arrive over /api/events; polling is only the fallback while that stream is down.
        let eventStreamActive = false;
        let eventStreamRetryTimer = null;
        let eventStreamController = null;
        let pageUnloading = false;
        let liveProgress = {jobId: '', percent: null, etaSeconds: null};
        let queueLoadInFlight = false;
        let lastQueueSignature = '';
        const selectedQueueIds = new Set();
        const finishedStatuses = new Set(['success', 'error', 'cancelled']);
        let queueEpoch = 0;
        let bulkEstimateSequence = 0;
        let bulkEstimate = null;
        let bulkDeleteBusy = false;
        let bulkDialogOpen = false;
        let bulkRestoreFocus = null;
        let batchImportBusy = false;
        let localPreviewBusy = false;
        let linkPreviewBusy = false;
        let displayedLogCount = 0;
        let progressJobId = '';
        let resultOpenPath = '';
        let visibleResult = null, resultJobId = '';
        let handoffSequence = 0, activeHandoff = null;
        const pendingHandoffs = new Set(), handoffStates = new Map();
        let queueHandoffViews = [];
        const workspaceProjects = {editor: '', uploader: ''}, projectReadSequence = {editor: 0, uploader: 0};
        const workspaceLabels = {editor: 'Auto Edit', uploader: t('app.dang_da_nen_tang')};
        const handoffLabels = {editor: t('app.chuyen_sang_auto_edit'), uploader: t('app.day_sang_dang_da_nen')};
        let toastTimer = null;
        let automaticUpdateSupported = false;
        let updateBannerIsPrerelease = false;
        let updateInstallMode = '';
        let pollFailureCount = 0;
        let translationProviderPresets = {};
        let translationApiKeySet = false;
        let lastTranslationProvider = 'notebook';
        let defaultTranslationInstructions = '';
        let translationInstructionPresets = {};
        let glossaryStore = {active_id: 'default', profiles: [{id: 'default', name: t('app.mac_dinh'), style_note: '', entries: []}]};
        let glossariesLoaded = false;
        let glossaryLoadSequence = 0;
        let channelPresetsStore = {active_id: '', presets: [], resolved_warnings: {}};
        let presetLoadSequence = 0;
        let applyPresetSequence = 0;
        let presetEditorDraft = null;
        let presetGlossaryDesired = 'default';
        let presetGlossaryTouched = false;
        let presetUploaderProfiles = [];
        let presetUploaderProfilesLoaded = false;
        let presetUploaderProfilesFailed = false;
        let audioSettingsState = {
            asr: {subtitle_source: 'ocr', asr_model: 'small', asr_language: '', asr_device: 'auto', asr_compute_type: 'auto', asr_vad_filter: true, asr_local_files_only: false, models: [], install_command: 'python -m pip install faster-whisper'},
            tts: {
                elevenlabs: {api_key_set: false, model: 'eleven_flash_v2_5', models: ['eleven_flash_v2_5', 'eleven_turbo_v2_5', 'eleven_multilingual_v2', 'eleven_v3'], language: 'vi', voice_id: '', workers: 2, max_workers: 10},
                azure_speech: {api_key_set: false, region: '', voice: '', workers: 4, max_workers: 10},
                providers: [],
            },
        };
        let capabilityTtsProviders = [];
        let audioSettingsSequence = 0;
        let asrStatusSequence = 0;
        let connectionOk = true;
        let cancellingJobId = '';
        let translationProviderName = 'Gemini';
        // Short name of the automation browser chosen in Settings (Chrome by default).
        let browserName = 'Chrome';

        function showToast(message, type = 'success') {
            clearTimeout(toastTimer);
            const toast = byId('toast');
            toast.textContent = message;
            toast.className = `toast ${type === 'error' ? 'error' : ''} show`;
            toastTimer = setTimeout(() => { toast.className = 'toast'; }, 3500);
        }

        function setConnection(ok) {
            if (connectionOk === ok) return;
            connectionOk = ok;
            byId('connection-banner').hidden = ok;
            if (ok) {
                pollFailureCount = 0;
                if (byId('process-caption').textContent === t('app.mat_ket_noi_cuc_bo')) byId('process-caption').textContent = t('app.san_sang');
                showToast(t('app.da_ket_noi_lai_voi'));
            }
        }

        // timeoutMs: 0 means no limit (preview download, MP4 upload, update install).
        async function fetchJson(url, options = {}) {
            const {timeoutMs: requestedTimeout, ...fetchOptions} = options;
            const method = (fetchOptions.method || 'GET').toUpperCase();
            const timeoutMs = requestedTimeout ?? (method === 'GET' ? 15000 : 60000);
            const headers = new Headers(fetchOptions.headers || {});
            if (window.VietSubToken) await window.VietSubToken.ready;
            headers.set('X-VietSub-Token', apiToken());
            const nextOptions = {...fetchOptions, headers};
            if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method) && !headers.has('Content-Type') && !(fetchOptions.body instanceof FormData)) {
                headers.set('Content-Type', 'application/json');
                if (fetchOptions.body == null) nextOptions.body = '{}';
            }
            const controller = timeoutMs ? new AbortController() : null;
            const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
            if (controller) nextOptions.signal = controller.signal;
            let response;
            try {
                response = await fetch(url, nextOptions);
            } catch (cause) {
                setConnection(false);
                const error = new Error(cause?.name === 'AbortError'
                    ? t('app.vietsub_studio_khong_phan_hoi', {timeoutMs: Math.round(timeoutMs / 1000)})
                    : t('app.mat_ket_noi_toi_may'));
                error.network = true;
                throw error;
            } finally {
                if (timer) clearTimeout(timer);
            }
            setConnection(true);
            let data = {};
            try { data = await response.json(); } catch (_) {}
            if (!response.ok) {
                const error = new Error(data.error || `HTTP ${response.status}`);
                error.status = response.status;
                throw error;
            }
            return data;
        }

        const busyActions = new Set();
        // Ignore a second click while the same action is still waiting for the server.
        async function runOnce(key, action) {
            if (busyActions.has(key)) return;
            busyActions.add(key);
            try { await action(); } finally { busyActions.delete(key); }
        }

        // force: the user's "check now" button, which also works with the automatic check off.
        async function checkForUpdate(force = false) {
            const pill = byId('version-pill');
            const help = byId('check-update-help');
            try {
                const data = await fetchJson(force ? '/api/update?force=1' : '/api/update');
                if (help) help.textContent = '';
                if (data.check_disabled || data.check_failed) {
                    // Not "latest": the app does not know, so it only states its own version.
                    updateBannerIsPrerelease = false;
                    pill.className = 'status-pill';
                    pill.querySelector('span').textContent = `v${data.current_version}`;
                    pill.title = data.check_disabled ? t('app.da_tat_tu_kiem_tra') : t('app.chua_kiem_tra_duoc_ban');
                    if (help && force) help.textContent = t('app.chua_kiem_tra_duoc_khong');
                } else if (data.update_available) {
                    automaticUpdateSupported = Boolean(data.automatic_update_supported);
                    updateBannerIsPrerelease = Boolean(data.is_prerelease);
                    updateInstallMode = String(data.install_mode || '');
                    pill.className = 'status-pill update';
                    pill.querySelector('span').textContent = t('app.co_v_latest_version', {latest_version: data.latest_version});
                    const bannerLabel = byId('update-banner-label');
                    if (bannerLabel) {
                        bannerLabel.textContent = data.is_prerelease ? t('app.ban_cap_nhat_beta') : t('shell.ban_cap_nhat_moi');
                    }
                    byId('update-title').textContent = t('app.vietsub_studio_v_latest_version', {latest_version: data.latest_version});
                    byId('update-copy').textContent = !automaticUpdateSupported
                        ? t('app.ban_dang_dung_v_current_2', {current_version: data.current_version})
                        : updateInstallMode === 'installer'
                            ? t('app.ban_dang_dung_v_current_installer', {current_version: data.current_version})
                            : t('app.ban_dang_dung_v_current', {current_version: data.current_version});
                    byId('update-btn').textContent = automaticUpdateSupported ? t('app.tai_cai_ngay') : t('app.mo_trang_tai');
                    byId('update-banner').hidden = false;
                    showToast(t('app.co_ban_cap_nhat_v', {latest_version: data.latest_version}));
                    if (help && force) {
                        help.textContent = data.is_prerelease
                            ? t('app.co_ban_beta_v_latest', {latest_version: data.latest_version})
                            : t('app.co_ban_moi_v_latest', {latest_version: data.latest_version});
                    }
                } else {
                    updateBannerIsPrerelease = false;
                    pill.className = 'status-pill ready';
                    pill.querySelector('span').textContent = t('app.v_current_version_moi_nhat', {current_version: data.current_version});
                    pill.title = '';
                    byId('update-banner').hidden = true;
                    if (help && force) {
                        help.textContent = data.channel === 'beta'
                            ? t('app.ban_dang_dung_ban_moi_beta', {current_version: data.current_version})
                            : t('app.ban_dang_dung_ban_moi', {current_version: data.current_version});
                    }
                }
            } catch (_) {
                pill.querySelector('span').textContent = `v${appVersion}`;
                if (help && force) help.textContent = t('app.chua_kiem_tra_duoc_ban_2');
            }
        }

        function hideStaleBetaBanner() {
            if (!updateBannerIsPrerelease) return;
            updateBannerIsPrerelease = false;
            byId('update-banner').hidden = true;
            const pill = byId('version-pill');
            if (pill) {
                pill.className = 'status-pill';
                const label = pill.querySelector('span');
                if (label) label.textContent = `v${appVersion}`;
                pill.title = t('app.da_tat_tu_kiem_tra');
            }
            const help = byId('check-update-help');
            if (help) help.textContent = '';
        }

        async function installUpdate() {
            const button = byId('update-btn');
            button.disabled = true;
            button.textContent = automaticUpdateSupported ? t('app.dang_tai_kiem_tra') : t('app.dang_mo_trang_tai');
            try {
                if (!automaticUpdateSupported) {
                    await fetchJson('/api/update/open', {method: 'POST'});
                    showToast(t('app.da_mo_trang_github_releases'));
                    button.disabled = false;
                    button.textContent = t('app.mo_trang_tai');
                    return;
                }
                const data = await fetchJson('/api/update/install', {method: 'POST', timeoutMs: 0});
                const isInstaller = (data.install_mode || updateInstallMode) === 'installer';
                button.textContent = isInstaller ? t('app.dang_chay_bo_cai_dat') : t('app.dang_khoi_dong_lai');
                byId('update-copy').textContent = isInstaller
                    ? t('app.da_xac_minh_bo_cai_dat_moi')
                    : (data.message || t('app.da_tai_xong_app_dang'));
                showToast(t('app.dang_cai_vietsub_studio_v', {version: data.version}));
            } catch (error) {
                if (error.status === 409) {
                    // A job or preview is still running: wait and let the user try again later.
                    showToast(error.message, 'error');
                    button.disabled = false;
                    button.textContent = t('app.tai_cai_ngay');
                    return;
                }
                try {
                    await fetchJson('/api/update/open', {method: 'POST'});
                    showToast(t('app.message_da_mo_github_de', {message: error.message}), 'error');
                } catch (_) {
                    showToast(error.message, 'error');
                }
                button.disabled = false;
                button.textContent = t('app.mo_trang_tai');
                automaticUpdateSupported = false;
            }
        }

        function cleanName(value) {
            return (value || t('app.ten_video')).replace(/[<>:"/\\|?*\x00-\x1F]/g, ' ').replace(/\s+/g, ' ').trim() || t('app.ten_video');
        }

        function updateNamePreview() {
            const name = cleanName(byId('project-name').value || currentPreview?.video_title);
            byId('preview-video-name').textContent = `${name}.mp4`;
            byId('preview-sub-name').textContent = `${name}.raw.srt · ${name}.vi.srt`;
        }

        function setUrlError(message = '') {
            const input = byId('url-input');
            byId('url-error').textContent = message;
            input.classList.toggle('invalid', Boolean(message));
            input.setAttribute('aria-invalid', message ? 'true' : 'false');
        }

        function invalidatePreview(status = t('app.nguon_da_thay_doi_hay')) {
            previewRequestId += 1;
            currentPreview = null;
            const player = byId('preview-player');
            player.pause(); player.removeAttribute('src'); player.removeAttribute('data-preview-id'); player.load(); player.hidden = true;
            const stage = byId('video-stage');
            stage.style.aspectRatio = ''; stage.style.minHeight = ''; stage.style.width = ''; stage.style.height = '';
            byId('preview-placeholder').hidden = false; byId('crop-box').hidden = true; byId('crop-tools').hidden = true;
            byId('preview-title').textContent = t('app.chua_co_video'); byId('crop-summary').textContent = 'Crop: —';
            byId('preview-status').value = status; byId('add-queue-btn').disabled = true;
            window.VietSubWorkbench?.previewChanged(null);
        }

        function formatMegabytes(bytes) {
            return (Number(bytes || 0) / 1048576).toFixed(1).replace('.', ',');
        }

        // prefix 'preview' is the panel under the composer, 'job' the one in the job progress card.
        function renderDownloadProgress(download, prefix = 'job') {
            window.VietSubWorkbench?.downloadChanged(download, prefix);
            const box = byId(`${prefix}-download`);
            if (!download || !download.active) { box.hidden = true; return; }
            box.hidden = false;
            const phases = {start: t('app.dang_chuan_bi_tai'), capture: t('app.dang_doc_trang_video'), captcha: t('app.dang_cho_ban_thao_tac', {browserName}), download: t('app.dang_tai')};
            byId(`${prefix}-download-label`).textContent = `${phases[download.phase] || t('app.dang_tai')} · ${sourceLabels[download.source] || 'video'}`;
            const parts = [];
            if (download.percent != null) parts.push(`${download.percent}%`);
            if (download.downloaded) parts.push(download.total ? `${formatMegabytes(download.downloaded)}/${formatMegabytes(download.total)} MB` : `${formatMegabytes(download.downloaded)} MB`);
            if (download.speed) parts.push(`${formatMegabytes(download.speed)} MB/s`);
            byId(`${prefix}-download-stats`).textContent = parts.join(' · ');
            const known = download.percent != null;
            const bar = byId(`${prefix}-download-bar`);
            bar.setAttribute('aria-valuenow', String(known ? download.percent : 0));
            bar.classList.toggle('indeterminate', !known);
            byId(`${prefix}-download-fill`).style.width = `${known ? download.percent : 0}%`;
            const notice = byId(`${prefix}-download-notice`);
            notice.hidden = !download.notice;
            notice.textContent = download.notice || '';
        }

        // While a preview downloads, poll its live progress (percent, speed, captcha notice).
        function startDownloadWatch() {
            stopDownloadWatch();
            const tick = async () => {
                try {
                    const data = await fetchJson(`/api/progress?after=${displayedLogCount}`);
                    if (downloadWatchTimer) renderDownloadProgress(data.download, 'preview');
                } catch (_) {}
            };
            downloadWatchTimer = setInterval(tick, 700);
            tick();
        }

        function stopDownloadWatch() {
            if (downloadWatchTimer) clearInterval(downloadWatchTimer);
            downloadWatchTimer = null;
            renderDownloadProgress(null, 'preview');
        }

        // Match the backend's share-text extraction; validate whole host boundaries and
        // keep query tokens (notably Xiaohongshu xsec_token) intact.
        function parseShareLinks(text) {
            const domains = ['douyin.com', 'iesdouyin.com', 'kuaishou.com', 'chenzhongtech.com', 'gifshow.com',
                'xiaohongshu.com', 'bilibili.com', 'tiktok.com', 'youtube.com', 'youtube-nocookie.com'];
            const shortHosts = ['youtu.be', 'www.youtu.be', 'b23.tv', 'www.b23.tv', 'xhslink.com', 'www.xhslink.com'];
            const urls = [], unsupported = [], seen = new Set();
            let duplicates = 0;
            for (const match of String(text || '').matchAll(/https?:\/\/[A-Za-z0-9\-._~:/?#\[\]@!$&()*+,;=%]+/gi)) {
                const candidate = match[0].replace(/[.,;:!?)\]}'"]+$/g, '');
                try {
                    const url = new URL(candidate), host = url.hostname.toLowerCase().replace(/\.$/, '');
                    if (url.username || url.password || (!shortHosts.includes(host) && !domains.some(domain => host === domain || host.endsWith(`.${domain}`)))) {
                        unsupported.push(candidate); continue;
                    }
                    const value = url.href;
                    if (seen.has(value)) { duplicates += 1; continue; }
                    seen.add(value); urls.push(value);
                } catch (_) { unsupported.push(candidate); }
            }
            return {urls, unsupported, duplicates};
        }

        function refreshComposerControls() {
            const busy = batchImportBusy || localPreviewBusy || linkPreviewBusy;
            const parsed = parseShareLinks(byId('url-input').value);
            byId('char-count').textContent = parsed.urls.length ? `${parsed.urls.length} link` : t('app.count_ky_tu', {count: byId('url-input').value.length});
            byId('prepare-btn').disabled = busy || parsed.urls.length > 1;
            byId('prepare-btn').title = parsed.urls.length > 1 ? t('app.dung_them_nhieu_link_preview') : t('app.tao_preview_de_chinh_crop');
            byId('batch-queue-btn').disabled = busy || !parsed.urls.length;
            byId('batch-queue-btn').textContent = t('app.them_value_link_vao_hang', {value: parsed.urls.length || ''}).replace('  ', ' ');
            for (const id of ['local-video-btn', 'local-batch-btn', 'local-video-input', 'url-input']) byId(id).disabled = busy;
            byId('add-queue-btn').disabled = busy || !currentPreview?.video_resolution;
            byId('local-drop-zone').setAttribute('aria-disabled', String(busy));
        }

        async function enqueueSequentially(items, enqueue, progress = () => {}) {
            const failures = [];
            let added = 0;
            for (let index = 0; index < items.length; index += 1) {
                progress(index + 1, items.length);
                try { await enqueue(items[index], index); added += 1; }
                catch (error) { failures.push({item: items[index], error: error.message || String(error)}); }
            }
            return {added, failures};
        }

        function showBatchResult(result, label, note = '') {
            byId('batch-import-status').textContent = t('app.da_them_added_video_value', {added: result.added, value: result.failures.length ? t('app.count_loi', {count: result.failures.length}) : '', value2: note ? ` ${note}` : ''});
            const list = byId('batch-import-errors'); list.replaceChildren();
            for (const failure of result.failures) {
                const item = document.createElement('li'); item.textContent = `${label(failure.item)}: ${failure.error}`; list.appendChild(item);
            }
            list.hidden = !result.failures.length;
        }

        async function importShareLinks() {
            if (batchImportBusy || localPreviewBusy || linkPreviewBusy) return;
            const parsed = parseShareLinks(byId('url-input').value);
            if (!parsed.urls.length) { setUrlError(t('app.chua_tim_thay_link_tu')); return; }
            const lang = byId('ocr-lang').value;
            batchImportBusy = true; refreshComposerControls(); renderQueue(); setUrlError();
            byId('batch-import-errors').replaceChildren();
            try {
                const result = await enqueueSequentially(parsed.urls, url => fetchJson('/api/queue', {
                    method: 'POST', body: JSON.stringify({url, lang}),
                }), (index, total) => { byId('batch-import-status').textContent = t('app.dang_them_link_index_total', {index, total}); });
                // Keep failed inputs for review; successful inputs cannot be re-added by accident.
                const previousInput = byId('url-input').value;
                const nextInput = result.failures.map(failure => failure.item).join('\n');
                byId('url-input').value = nextInput;
                if (nextInput !== previousInput) invalidatePreview();
                const notes = [];
                if (parsed.duplicates) notes.push(t('app.bo_duplicates_link_trung', {duplicates: parsed.duplicates}));
                if (parsed.unsupported.length) notes.push(t('app.bo_count_link_ngoai_nen', {count: parsed.unsupported.length}));
                showBatchResult(result, value => value, notes.join(' '));
                queueRevision = -1; await loadQueue();
            } finally { batchImportBusy = false; refreshComposerControls(); renderQueue(); }
        }

        async function importLocalFiles(files) {
            if (batchImportBusy || localPreviewBusy || linkPreviewBusy || !files.length) return;
            const lang = byId('ocr-lang').value;
            batchImportBusy = true; refreshComposerControls(); renderQueue();
            byId('batch-import-errors').replaceChildren();
            try {
                const result = await enqueueSequentially(files, async file => {
                    if (!/\.(mp4|mkv)$/i.test(file.name)) throw new Error(t('app.nhap_nhieu_file_ho_tro'));
                    const form = new FormData(); form.append('video', file);
                    const preview = await fetchJson('/api/previews/local', {method: 'POST', body: form, timeoutMs: 0});
                    await fetchJson('/api/queue', {method: 'POST', body: JSON.stringify({
                        url: preview.source_url, preview_id: preview.id, lang,
                        crop_coords: preview.crop_coords, video_resolution: preview.video_resolution || null,
                    })});
                }, (index, total) => { byId('batch-import-status').textContent = t('app.dang_nap_file_index_total', {index, total}); });
                showBatchResult(result, file => file.name);
                byId('local-video-input').value = '';
                queueRevision = -1; await loadQueue();
            } finally { batchImportBusy = false; refreshComposerControls(); renderQueue(); }
        }

        function dropLocalFiles(event) {
            event.preventDefault(); byId('local-drop-zone').classList.remove('is-dragover');
            if (batchImportBusy || localPreviewBusy || linkPreviewBusy) return;
            const files = Array.from(event.dataTransfer?.files || []);
            if (files.length) document.dispatchEvent(new CustomEvent('vietsub:drop', {detail: {target: 'local-drop-zone', count: files.length}}));
            if (files.length > 1) return importLocalFiles(files);
            if (files.length === 1) return prepareLocalPreview(files[0]);
        }

        function setButtonCaption(button, text) {
            button.textContent = text;
            window.VietSubIcons?.hydrateButton?.(button);
        }

        // A busy button label: spinner and text built from nodes, so the text never goes through markup.
        function busyLabel(text) {
            const label = document.createElement('span'); label.className = 'btn-busy-label';
            const spinner = document.createElement('i'); spinner.className = 'spinner';
            const caption = document.createElement('span'); caption.textContent = text;
            label.append(spinner, caption);
            return label;
        }

        async function preparePreview(event) {
            event.preventDefault();
            if (batchImportBusy || localPreviewBusy || linkPreviewBusy) return;
            const url = byId('url-input').value.trim();
            if (!url) { setUrlError(t('app.hay_dan_link_video_hoac')); return; }
            if (parseShareLinks(url).urls.length > 1) { setUrlError(t('app.dung_them_nhieu_link_de')); return; }
            linkPreviewBusy = true; refreshComposerControls();
            setUrlError();
            invalidatePreview(t('app.dang_chuan_bi'));
            const requestId = previewRequestId;
            const button = byId('prepare-btn');
            button.disabled = true;
            button.replaceChildren(busyLabel(t('app.dang_tai_preview')));
            startDownloadWatch();
            try {
                const data = await fetchJson('/api/previews', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({url}), timeoutMs: 0 });
                if (requestId !== previewRequestId) return;
                applyPreview(data);
                showToast(t('app.preview_da_san_sang_keo'));
            } catch (error) {
                if (requestId !== previewRequestId) return;
                byId('preview-status').value = t('app.chuan_bi_that_bai');
                showToast(error.message, 'error');
            } finally {
                stopDownloadWatch();
                linkPreviewBusy = false;
                setButtonCaption(button, t('app.tai_preview'));
                refreshComposerControls();
            }
        }

        // In the desktop window the native dialog gives the real path: the video is used in
        // place (no upload, no %TEMP% copy). The browser fallback still uploads the MP4.
        async function chooseLocalVideo() {
            if (batchImportBusy || localPreviewBusy || linkPreviewBusy) return;
            const api = window.pywebview && window.pywebview.api;
            if (!api || typeof api.choose_local_video !== 'function') { byId('local-video-input').click(); return; }
            localPreviewBusy = true; refreshComposerControls();
            invalidatePreview(t('app.dang_mo_hop_thoai_chon'));
            const requestId = previewRequestId;
            const button = byId('local-video-btn');
            button.disabled = true;
            try {
                const data = await api.choose_local_video();
                if (requestId !== previewRequestId) return;
                if (!data) { byId('preview-status').value = t('app.chua_chon_video'); return; }
                if (data.error) { byId('preview-status').value = t('app.khong_nap_duoc_video'); showToast(data.error, 'error'); return; }
                applyPreview(data);
                showToast(t('app.video_tren_may_da_san'));
            } catch (error) {
                if (requestId !== previewRequestId) return;
                byId('preview-status').value = t('app.khong_nap_duoc_video');
                showToast(error.message || String(error), 'error');
            } finally {
                localPreviewBusy = false; refreshComposerControls();
            }
        }

        function applyPreview(data) {
            currentPreview = data;
            if (data.source_type !== 'local') byId('url-input').value = data.source_url;
            const projectName = byId('project-name');
            if (data.video_title && (!projectName.value.trim() || projectName.value.trim() === autoProjectName)) {
                projectName.value = data.video_title;
                autoProjectName = data.video_title;
            } else if (projectName.value.trim() !== autoProjectName) {
                autoProjectName = '';
            }
            updateNamePreview();
            byId('preview-placeholder').hidden = true;
            const player = byId('preview-player');
            player.hidden = false;
            player.dataset.previewId = data.id;
            player.src = `${data.video_url}?v=${Date.now()}`;
            player.load();
            setCrop(data.crop_coords || {crop_x: 0, crop_y: 0, crop_width: 1, crop_height: 1});
            byId('crop-box').hidden = false;
            byId('crop-tools').hidden = false;
            const sourceLabel = data.source_type === 'local' ? 'LOCAL · ' : '';
            byId('preview-title').textContent = `${sourceLabel}${data.video_title || data.video_id}`;
            byId('preview-status').value = t('app.dang_doc_do_phan_giai');
            byId('add-queue-btn').disabled = true;
            window.VietSubWorkbench?.previewChanged(data);
            document.dispatchEvent(new CustomEvent('vietsub:preview-ready', {detail: {target: 'preview-viewport', source: data.source_type || 'link'}}));
        }

        async function prepareLocalPreview(fileOrEvent) {
            if (batchImportBusy || localPreviewBusy || linkPreviewBusy) return;
            const input = byId('local-video-input');
            const files = fileOrEvent?.name ? [fileOrEvent] : Array.from(input.files || []);
            if (files.length > 1) return importLocalFiles(files);
            const file = files[0];
            if (!file) return;
            localPreviewBusy = true; refreshComposerControls();
            invalidatePreview(t('app.dang_tai_video_len_app'));
            const requestId = previewRequestId;
            const button = byId('local-video-btn');
            button.disabled = true;
            button.replaceChildren(busyLabel(t('app.dang_nap_video')));
            byId('preview-status').value = t('app.dang_tai_video_len_app');
            const form = new FormData(); form.append('video', file);
            try {
                const data = await fetchJson('/api/previews/local', {method:'POST', body:form, timeoutMs: 0});
                if (requestId !== previewRequestId) return;
                applyPreview(data);
                showToast(t('app.video_local_da_san_sang'));
            } catch (error) {
                if (requestId !== previewRequestId) return;
                byId('preview-status').value = t('app.khong_nap_duoc_video');
                showToast(error.message, 'error');
            } finally {
                localPreviewBusy = false;
                input.value = '';
                setButtonCaption(button, t('app.chon_video'));
                refreshComposerControls();
            }
        }

        function clamp(value, min, max) { return Math.min(max, Math.max(min, value)); }

        function setCrop(next, updateInputs = true) {
            const minSize = .04;
            let x = clamp(Number(next.crop_x) || 0, 0, 1 - minSize);
            let y = clamp(Number(next.crop_y) || 0, 0, 1 - minSize);
            let width = clamp(Number(next.crop_width) || minSize, minSize, 1 - x);
            let height = clamp(Number(next.crop_height) || minSize, minSize, 1 - y);
            crop = { crop_x: x, crop_y: y, crop_width: width, crop_height: height };
            const box = byId('crop-box');
            box.style.left = `${x * 100}%`; box.style.top = `${y * 100}%`;
            box.style.width = `${width * 100}%`; box.style.height = `${height * 100}%`;
            if (updateInputs) {
                byId('crop-x').value = (x * 100).toFixed(1); byId('crop-y').value = (y * 100).toFixed(1);
                byId('crop-width').value = (width * 100).toFixed(1); byId('crop-height').value = (height * 100).toFixed(1);
            }
            byId('crop-summary').textContent = t('app.crop_x_x_y_y', {x: Math.round(x*100), y: Math.round(y*100), width: Math.round(width*100), height: Math.round(height*100)});
        }

        function cropFromInputs() {
            setCrop({
                crop_x: Number(byId('crop-x').value) / 100,
                crop_y: Number(byId('crop-y').value) / 100,
                crop_width: Number(byId('crop-width').value) / 100,
                crop_height: Number(byId('crop-height').value) / 100
            });
        }

        function startCropDrag(event) {
            if (!currentPreview || event.button !== 0) return;
            const stage = byId('video-stage').getBoundingClientRect();
            if (!stage.width || !stage.height) return;
            dragState = { startX: event.clientX, startY: event.clientY, crop: {...crop}, handle: event.target.dataset.handle || 'move', stage };
            event.preventDefault();
            event.currentTarget.setPointerCapture?.(event.pointerId);
        }

        function moveCrop(event) {
            if (!dragState) return;
            const dx = (event.clientX - dragState.startX) / dragState.stage.width;
            const dy = (event.clientY - dragState.startY) / dragState.stage.height;
            const base = dragState.crop;
            let next = {...base};
            if (dragState.handle === 'move') {
                next.crop_x = clamp(base.crop_x + dx, 0, 1 - base.crop_width);
                next.crop_y = clamp(base.crop_y + dy, 0, 1 - base.crop_height);
            } else {
                const west = dragState.handle.includes('w');
                const north = dragState.handle.includes('n');
                if (west) { const right = base.crop_x + base.crop_width; next.crop_x = clamp(base.crop_x + dx, 0, right - .04); next.crop_width = right - next.crop_x; }
                else { next.crop_width = clamp(base.crop_width + dx, .04, 1 - base.crop_x); }
                if (north) { const bottom = base.crop_y + base.crop_height; next.crop_y = clamp(base.crop_y + dy, 0, bottom - .04); next.crop_height = bottom - next.crop_y; }
                else { next.crop_height = clamp(base.crop_height + dy, .04, 1 - base.crop_y); }
            }
            setCrop(next);
        }

        function endCropDrag() { dragState = null; }

        async function saveDefaultCrop() {
            try {
                await fetchJson('/api/settings', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({crop_coords: crop}) });
                byId('setting-crop').value = JSON.stringify(crop);
                window.VietSubWorkbench?.syncDefaultCropBadges?.(crop);
                if (typeof CustomEvent === 'function') document.dispatchEvent?.(new CustomEvent('vietsub:saved', {detail: {target: byId('save-crop-btn')}}));
                showToast(t('app.da_luu_vung_ocr_lam'));
            } catch (error) { showToast(error.message, 'error'); }
        }

        async function addToQueue() {
            if (batchImportBusy || localPreviewBusy || linkPreviewBusy || !currentPreview) return;
            if (!currentPreview.video_resolution) {
                showToast(t('app.dang_doc_do_phan_giai_2'), 'error');
                return;
            }
            const button = byId('add-queue-btn');
            button.disabled = true;
            try {
                const payload = { url: currentPreview.source_url, preview_id: currentPreview.id, name: byId('project-name').value.trim(), lang: byId('ocr-lang').value, crop_coords: crop, video_resolution: currentPreview.video_resolution || null };
                const presetId = byId('queue-channel-preset')?.value || '';
                if (presetId) payload.channel_preset_id = presetId;
                await fetchJson('/api/queue', {
                    method: 'POST', headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify(payload)
                });
                showToast(t('app.da_them_video_vao_hang'));
                document.dispatchEvent(new CustomEvent('vietsub:queue-added', {detail: {target: 'queue-count'}}));
                clearComposer();
                await loadQueue();
            } catch (error) { showToast(error.message, 'error'); button.disabled = false; }
        }

        function clearComposer() {
            invalidatePreview(t('app.chua_chuan_bi'));
            autoProjectName = '';
            byId('url-input').value = ''; byId('project-name').value = '';
            byId('local-video-input').value = '';
            byId('char-count').textContent = t('app.0_ky_tu'); updateNamePreview(); refreshComposerControls();
        }

        function sourceReady(source) {
            const sources = healthReadiness.sources || {};
            if (Object.prototype.hasOwnProperty.call(sources, source)) return Boolean(sources[source]);
            return source === 'local' ? Boolean(healthReadiness.local) : Boolean(healthReadiness.douyin);
        }

        function progressWidth(step, status) {
            if (status === 'success') return 100;
            return [8, 28, 52, 78, 100][stepIndex[step] ?? 0];
        }

        function formatDiskBytes(value) {
            const bytes = Math.max(0, Number(value) || 0);
            if (bytes < 1000) return `${Math.round(bytes)} B`;
            const units = ['KB', 'MB', 'GB', 'TB'];
            const power = Math.min(Math.floor(Math.log(bytes) / Math.log(1000)), units.length);
            return `${(bytes / 1000 ** power).toLocaleString('vi-VN', {maximumFractionDigits: 1})} ${units[power - 1]}`;
        }

        function isOlderFinished(job, now = Date.now()) {
            if (!finishedStatuses.has(job.status)) return false;
            // Queue timestamps are Unix seconds. Prefer completion time over creation.
            const value = job.finished_at || job.created_at;
            const timestamp = typeof value === 'number' ? value * 1000 : Date.parse(value);
            return Number.isFinite(timestamp) && timestamp > 0 && timestamp < now - 3 * 86400000;
        }

        function selectedQueueJobs() {
            return queueJobs.filter(job => job.status !== 'running' && selectedQueueIds.has(job.id));
        }

        function bulkPayload() {
            return {ids: selectedQueueJobs().map(job => job.id),
                delete_files: bulkDialogOpen ? byId('bulk-delete-files').checked : true,
                keep_srt: bulkDialogOpen ? byId('bulk-keep-srt').checked : true};
        }

        function bulkEstimateKey() {
            return JSON.stringify([bulkPayload(), queueJobs.map(job => [job.id, job.status]), selectedQueueJobs().map(job =>
                [job.id, job.status, job.disk_bytes, job.disk_bytes_with_srt, job.finished_at])]);
        }

        function updateBulkControls() {
            const selectable = queueJobs.filter(job => job.status !== 'running');
            const count = selectedQueueJobs().length, all = byId('queue-select-all');
            all.checked = Boolean(selectable.length) && count === selectable.length;
            all.indeterminate = count > 0 && count < selectable.length;
            all.disabled = bulkDeleteBusy || !selectable.length;
            byId('queue-selection-count').textContent = t('app.count_da_chon', {count});
            byId('bulk-delete-btn').disabled = bulkDeleteBusy || !count;
            byId('queue-clear-selection').disabled = bulkDeleteBusy || !count;
            byId('queue-select-success').disabled = bulkDeleteBusy || !queueJobs.some(job => job.status === 'success');
            byId('queue-select-finished').disabled = bulkDeleteBusy || !queueJobs.some(job => finishedStatuses.has(job.status));
            byId('queue-select-old').disabled = bulkDeleteBusy || !queueJobs.some(job => isOlderFinished(job));
            byId('clear-finished-btn').disabled = byId('queue-select-finished').disabled;
            const estimate = bulkEstimate?.key === bulkEstimateKey() ? bulkEstimate : null;
            const badge = byId('queue-disk-badge');
            badge.textContent = !count ? t('app.0_b_co_the_don') : estimate?.data ? t('app.diskbytes_co_the_don', {diskBytes: formatDiskBytes(estimate.data.reclaimable_bytes)}) : estimate?.error ? t('app.chua_do_duoc') : t('app.dang_tinh');
            badge.setAttribute('aria-busy', String(count > 0 && !estimate?.data && !estimate?.error));
            if (!bulkDialogOpen) return;
            byId('bulk-delete-count').textContent = t('app.count_job_da_chon', {count});
            byId('bulk-keep-srt').disabled = bulkDeleteBusy || !byId('bulk-delete-files').checked;
            for (const id of ['bulk-delete-records', 'bulk-delete-files', 'bulk-delete-cancel']) byId(id).disabled = bulkDeleteBusy;
            const failures = estimate?.data?.failures || estimate?.failures || [];
            byId('bulk-estimate-retry').hidden = !estimate?.error && !failures.length;
            byId('bulk-estimate-retry').disabled = bulkDeleteBusy;
            const eligible = selectedQueueJobs().filter(job => !failures.some(failure => failure.id === job.id)).length;
            byId('bulk-delete-confirm').disabled = bulkDeleteBusy || !eligible || !estimate?.data || estimate.data.selected_count === 0;
            byId('bulk-delete-confirm').textContent = bulkDeleteBusy ? t('app.dang_xoa') : byId('bulk-delete-files').checked ? t('app.xoa_video_file_tam') : t('app.xoa_ban_ghi');
            byId('bulk-delete-estimate').textContent = estimate?.error ? t('app.khong_do_duoc_dung_luong', {error: estimate.error}) : estimate?.data ?
                t('app.co_the_giai_phong_diskbytes', {diskBytes: formatDiskBytes(estimate.data.reclaimable_bytes), bulk: byId('bulk-delete-files').checked ? t('app.dung_luong_thuc_te_duoc') : t('app.toan_bo_file_duoc_giu')}) : t('app.dang_kiem_tra_dung_luong');
            renderBulkFailures(failures);
        }

        function renderBulkFailures(failures) {
            const list = byId('bulk-delete-failures'); list.replaceChildren(); list.hidden = !failures.length;
            for (const failure of failures) {
                const item = document.createElement('li');
                const job = queueJobs.find(job => job.id === failure.id);
                item.textContent = `${job?.project_name || job?.video_title || failure.id}: ${failure.error}`;
                list.appendChild(item);
            }
        }

        async function refreshBulkEstimate(force = false) {
            const key = bulkEstimateKey();
            if (bulkDeleteBusy || (!force && bulkEstimate?.key === key)) { updateBulkControls(); return; }
            const sequence = ++bulkEstimateSequence;
            bulkEstimate = {key}; updateBulkControls();
            const payload = bulkPayload();
            if (!payload.ids.length) return;
            try {
                const data = await fetchJson('/api/queue/bulk-delete', {method: 'POST', body: JSON.stringify({...payload, dry_run: true})});
                if (sequence !== bulkEstimateSequence || key !== bulkEstimateKey()) return;
                if (!Number.isFinite(data.reclaimable_bytes) || !Number.isInteger(data.selected_count) || !Array.isArray(data.failures)) throw new Error(t('app.may_chu_chua_tra_ve'));
                bulkEstimate = {key, data};
            } catch (error) {
                if (sequence !== bulkEstimateSequence || key !== bulkEstimateKey()) return;
                bulkEstimate = {key, error: error.message};
            }
            updateBulkControls();
        }

        function setQueueSelection(mode) {
            if (bulkDeleteBusy) return;
            selectedQueueIds.clear();
            for (const job of queueJobs) {
                if (job.status === 'running') continue;
                if (mode === 'all' || (mode === 'success' && job.status === 'success') || (mode === 'finished' && finishedStatuses.has(job.status)) || (mode === 'old' && isOlderFinished(job))) selectedQueueIds.add(job.id);
            }
            renderQueue();
        }

        function openBulkDelete() {
            if (bulkDeleteBusy || !selectedQueueJobs().length) return;
            bulkRestoreFocus = document.activeElement;
            bulkDialogOpen = true;
            byId('bulk-delete-records').checked = true; byId('bulk-delete-files').checked = false; byId('bulk-keep-srt').checked = true;
            byId('bulk-delete-dialog').showModal();
            byId('bulk-delete-cancel').focus();
            refreshBulkEstimate();
        }

        function closeBulkDelete() {
            if (bulkDeleteBusy) return;
            bulkDialogOpen = false; byId('bulk-delete-dialog').close();
            (bulkRestoreFocus?.isConnected && !bulkRestoreFocus.disabled ? bulkRestoreFocus : byId('queue-title')).focus();
            refreshBulkEstimate();
        }

        async function deleteSelectedQueueJobs() {
            if (bulkDeleteBusy || !bulkDialogOpen || !bulkEstimate?.data || bulkEstimate.key !== bulkEstimateKey() || byId('bulk-delete-confirm').disabled) return;
            const payload = bulkPayload();
            bulkDeleteBusy = true; ++bulkEstimateSequence; ++queueEpoch;
            updateBulkControls(); renderQueue();
            try {
                const data = await fetchJson('/api/queue/bulk-delete', {method: 'POST', body: JSON.stringify({...payload, dry_run: false})});
                ++queueEpoch; queueRevision = -1;
                const deleted = new Set(data.deleted_ids || []);
                for (const id of deleted) selectedQueueIds.delete(id);
                // The reply lists the whole queue; this view holds one filtered page, which loadQueue fetches again below.
                queueJobs = queueJobs.filter(job => !deleted.has(job.id));
                lastQueueSignature = JSON.stringify(queueJobs);
                if (deleted.size) hideResult();
                const failures = data.failures || [];
                byId('queue-bulk-status').textContent = t('app.da_xoa_count_ban_ghi', {count: deleted.size, diskBytes: formatDiskBytes(data.freed_bytes), value: failures.length ? t('app.count_loi', {count: failures.length}) : ''});
                bulkDeleteBusy = false; bulkEstimate = null;
                if (failures.length) {
                    // Leave failed jobs selected and report the server's per-job result.
                    bulkEstimate = {key: bulkEstimateKey(), failures, error: t('app.mot_so_job_chua_xoa')};
                    renderQueue(); renderBulkFailures(failures);
                } else { closeBulkDelete(); renderQueue(); }
                if (deleted.size) window.VietSubVFX?.dissolve?.(byId('queue-bulk-status'));
            } catch (error) {
                bulkDeleteBusy = false;
                bulkEstimate = {key: bulkEstimateKey(), error: error.message};
                renderQueue();
            } finally {
                bulkDeleteBusy = false; queueRevision = -1;
                await loadQueue();
            }
        }

        function sameResult(left, right) {
            if (!left || !right) return false;
            if (left === right) return true;
            for (const key of ['translated_srt', 'project_dir']) {
                if (left[key] && right[key]) return left[key] === right[key];
            }
            return Boolean(left.video && left.raw_srt && left.video === right.video && left.raw_srt === right.raw_srt);
        }

        function findResultJobId(result, preferred = '') {
            // Old queueResult objects have paths, not job IDs. Paths only identify a matching
            // queue entry locally; the handoff API always receives that entry's ID, never paths.
            if (preferred) return preferred;
            const matches = queueJobs.filter(job => job.status === 'success' && sameResult(result, job.result));
            return matches.length === 1 ? matches[0].id : '';
        }

        function updateHandoffView(view) {
            const state = handoffStates.get(view.jobId);
            for (const name of ['editor', 'uploader']) {
                const button = view.buttons[name], pending = pendingHandoffs.has(`${view.jobId}:${name}`);
                button.disabled = !view.jobId || view.deleted || pending || bulkDeleteBusy;
                button.textContent = pending ? t('app.dang_ban_giao_sang_value', {value: workspaceLabels[name]}) : handoffLabels[name];
                button.setAttribute('aria-busy', String(pending));
                button.dataset.handoffJob = view.jobId;
                button.dataset.handoffWorkspace = name;
            }
            view.status.textContent = view.deleted ? t('app.da_don_video_nguon_khong') :
                !view.jobId ? t('app.chua_xac_dinh_duoc_job') : state?.message || '';
            view.status.dataset.state = view.deleted || !view.jobId ? 'error' : state?.state || '';
        }

        function refreshHandoffViews() {
            if (visibleResult && !resultJobId) resultJobId = findResultJobId(visibleResult);
            byId('result-handoff-actions').hidden = !visibleResult;
            updateHandoffView({jobId: resultJobId, deleted: visibleResult?.source_video_deleted === true,
                buttons: {editor: byId('result-editor-btn'), uploader: byId('result-uploader-btn')}, status: byId('result-handoff-status')});
            for (const view of queueHandoffViews) updateHandoffView(view);
        }

        function queueHandoffActions(job) {
            const group = document.createElement('div'); group.className = 'handoff-actions';
            group.setAttribute('aria-label', t('app.ban_giao_value', {value: job.project_name || job.video_title || job.id}));
            const view = {jobId: job.id, deleted: job.result?.source_video_deleted === true, buttons: {}};
            for (const name of ['editor', 'uploader']) {
                const button = document.createElement('button'); button.type = 'button'; button.className = 'btn-ghost';
                button.onclick = () => handoffProject(job.id, name);
                view.buttons[name] = button; group.appendChild(button);
            }
            view.status = document.createElement('span'); view.status.className = 'handoff-status';
            view.status.setAttribute('role', 'status'); view.status.setAttribute('aria-live', 'polite');
            group.appendChild(view.status); queueHandoffViews.push(view); updateHandoffView(view);
            return group;
        }

        function validateProjectSnapshot(data, jobId, workspace, requireReady = false) {
            if (!data || data.job_id !== jobId || (requireReady && data.workspace !== workspace) ||
                !data.manifest || data.manifest.schema_version !== 1 || typeof data.manifest.project_id !== 'string' ||
                !data.availability || typeof data.availability.video !== 'boolean' || typeof data.availability.translated_srt !== 'boolean' ||
                typeof data.ready !== 'boolean') throw new Error(t('app.may_chu_tra_ve_project'));
            if (requireReady && (!data.ready || data.availability.video !== true || data.availability.translated_srt !== true)) {
                throw new Error(t('app.video_nguon_hoac_phu_de'));
            }
            return data;
        }

        async function handoffProject(jobId, workspace) {
            if (!jobId || !Object.hasOwn(workspaceLabels, workspace) || bulkDeleteBusy) return;
            const key = `${jobId}:${workspace}`;
            if (pendingHandoffs.has(key)) return;
            const knownJob = queueJobs.find(job => job.id === jobId);
            if (knownJob?.result?.source_video_deleted === true) return;
            const request = {sequence: ++handoffSequence, jobId, workspace, epoch: queueEpoch,
                navigation: window.VietSubWorkbench?.workspaceState().revision};
            const previous = activeHandoff;
            if (previous && previous.jobId !== jobId) handoffStates.delete(previous.jobId);
            if (previous && previous.workspace !== workspace) window.VietSubWorkbench?.projectStatus(previous.workspace, '', '');
            activeHandoff = request; pendingHandoffs.add(key); projectReadSequence[workspace]++;
            handoffStates.set(jobId, {state: 'loading', message: t('app.dang_kiem_tra_file_va', {value: workspaceLabels[workspace]})});
            window.VietSubWorkbench?.projectStatus(workspace, t('app.dang_kiem_tra_video_va'), 'loading');
            refreshHandoffViews();
            try {
                const data = await fetchJson(`/api/projects/${encodeURIComponent(jobId)}/handoff`, {
                    method: 'POST', body: JSON.stringify({workspace}),
                });
                if (activeHandoff !== request || request.epoch !== queueEpoch) return;
                validateProjectSnapshot(data, jobId, workspace, true);
                workspaceProjects[workspace] = jobId;
                window.VietSubWorkbench?.projectReceived(workspace, data);
                handoffStates.set(jobId, {state: 'ready', message: t('app.da_ban_giao_sang_value', {value: workspaceLabels[workspace], value2: workspace === 'editor' ? t('app.san_sang_auto_edit') : t('app.chua_upload_len_nen_tang')})});
                const navigation = window.VietSubWorkbench?.workspaceState().revision;
                // A late response may update staging data, but must not undo a user's tab/modal choice.
                if (navigation === request.navigation && !byId('workbench-shell').inert && !bulkDialogOpen) window.VietSubWorkbench?.selectWorkspace(workspace, true);
                showToast(t('app.da_nhan_project_trong_value', {value: workspaceLabels[workspace], value2: workspace === 'editor' ? t('app.san_sang_chinh_sua_va') : t('app.chua_upload_len_nen_tang_2')}));
            } catch (error) {
                if (activeHandoff !== request || request.epoch !== queueEpoch) return;
                const message = error.status === 409 ? t('app.message_video_goc_da_bi', {message: error.message}) : error.message;
                handoffStates.set(jobId, {state: 'error', message});
                window.VietSubWorkbench?.projectStatus(workspace, message, 'error');
                showToast(message, 'error');
            } finally {
                pendingHandoffs.delete(key);
                if (activeHandoff === request) {
                    activeHandoff = null;
                    if (request.epoch !== queueEpoch) {
                        handoffStates.delete(jobId);
                        window.VietSubWorkbench?.projectStatus(workspace, t('app.hang_doi_da_thay_doi'), 'error');
                    }
                }
                refreshHandoffViews();
            }
        }

        async function refreshProject(workspace, jobId) {
            if (!Object.hasOwn(workspaceProjects, workspace) || !jobId || workspaceProjects[workspace] !== jobId) return;
            const sequence = ++projectReadSequence[workspace];
            window.VietSubWorkbench?.projectStatus(workspace, t('app.dang_kiem_tra_lai_video'), 'loading');
            try {
                const data = await fetchJson(`/api/projects/${encodeURIComponent(jobId)}?workspace=${encodeURIComponent(workspace)}`);
                if (sequence !== projectReadSequence[workspace] || workspaceProjects[workspace] !== jobId) return;
                validateProjectSnapshot(data, jobId, workspace);
                window.VietSubWorkbench?.projectReceived(workspace, data, {refresh: true});
            } catch (error) {
                if (sequence !== projectReadSequence[workspace]) return;
                window.VietSubWorkbench?.projectStatus(workspace, error.message, 'error');
            }
        }

        function renderQueue() {
            const list = byId('queue-list');
            for (const id of selectedQueueIds) {
                if (!queueJobs.some(job => job.id === id && job.status !== 'running')) selectedQueueIds.delete(id);
            }
            refreshBulkEstimate();
            const filtering = queueFilterActive();
            byId('queue-count').textContent = filtering ? `${queueMatched}/${queueTotal}` : queueTotal;
            renderQueueFilter();
            const queuedCount = queueCounts.queued || 0;
            const running = (queueCounts.running || 0) > 0;
            window.VietSubWorkbench?.setRunningJobs?.('vietsub', queueCounts.running || 0);
            const queueReady = queuedSourceTypes.every(sourceReady);
            renderQueuePager();
            byId('start-queue-btn').disabled = !queuedCount || running || !queueReady || batchImportBusy || bulkDeleteBusy;
            setButtonCaption(byId('start-queue-btn'), running ? t('app.dang_chay_tuan_tu') : !queueReady ? t('app.thieu_thanh_phan_bat_buoc') : t('app.chay_hang_doi_value', {value: queuedCount ? ` (${queuedCount})` : ''}));
            const cancelButton = byId('cancel-btn');
            // The running job can be filtered out or on another page; the whole-queue counts still know it runs.
            const runningJobId = queueJobs.find(job => job.status === 'running')?.id || queueRunningJobId;
            cancelButton.hidden = !runningJobId && !(queueCounts.running > 0);
            // "Đang huỷ…" only belongs to the job that was cancelled; the next job gets a usable button.
            if (!runningJobId || runningJobId !== cancellingJobId) {
                cancellingJobId = '';
                cancelButton.disabled = false;
                setButtonCaption(cancelButton, t('app.huy_job'));
            }
            queueHandoffViews = []; refreshHandoffViews();
            if (!queueJobs.length) {
                list.replaceChildren(filtering ? queueNoMatch() : queueEmptyState());
                return;
            }
            const active = document.activeElement;
            const focusJobId = active?.dataset.selectJob, focusHandoffJob = active?.dataset.handoffJob, focusHandoffWorkspace = active?.dataset.handoffWorkspace;
            const listIsVisible = !byId('workbench').hidden && !byId('workbench-shell').inert;
            let focusCheckbox = null, focusHandoff = null;
            list.replaceChildren();
            queueJobs.forEach((job, index) => {
                const row = document.createElement('article'); row.className = `queue-item ${job.status}${selectedQueueIds.has(job.id) ? ' is-selected' : ''}`; row.dataset.jobId = job.id;
                const top = document.createElement('div'); top.className = 'queue-item-top';
                const selectLabel = document.createElement('label'); selectLabel.className = 'queue-select';
                const checkbox = document.createElement('input'); checkbox.type = 'checkbox'; checkbox.checked = selectedQueueIds.has(job.id);
                checkbox.disabled = bulkDeleteBusy || job.status === 'running'; checkbox.dataset.selectJob = job.id;
                if (focusJobId === job.id && !checkbox.disabled) focusCheckbox = checkbox;
                checkbox.setAttribute('aria-label', t('app.chon_value', {value: job.project_name || job.video_title || `job ${index + 1}`}));
                selectLabel.title = job.status === 'running' ? t('app.khong_the_xoa_job_dang') : t('app.chon_de_don_hang_loat');
                checkbox.addEventListener('change', () => {
                    if (bulkDeleteBusy || job.status === 'running') return;
                    if (checkbox.checked) selectedQueueIds.add(job.id); else selectedQueueIds.delete(job.id);
                    row.classList.toggle('is-selected', checkbox.checked); refreshBulkEstimate();
                });
                selectLabel.appendChild(checkbox); top.appendChild(selectLabel);
                const info = document.createElement('div'); info.className = 'queue-item-info';
                const sourceLabel = sourceLabels[job.source_type] || 'Douyin';
                const sourceMeta = job.source_type === 'local' ? t('app.video_tren_may_2') : `${sourceLabel.toUpperCase()} · ID ${job.video_id || t('app.dang_cho_giai_ma')}`;
                const queueIndex = document.createElement('div'); queueIndex.className = 'queue-index'; queueIndex.textContent = `JOB ${String(job.position || queuePage * QUEUE_PAGE_SIZE + index + 1).padStart(2,'0')}`;
                const queueName = document.createElement('div'); queueName.className = 'queue-name'; queueName.textContent = job.project_name || job.video_title || (job.source_type === 'local' ? t('app.video_tren_may') : t('app.ten_tu_dong_tu_sourcelabel', {sourceLabel})); queueName.title = queueName.textContent;
                const queueId = document.createElement('div'); queueId.className = 'queue-id'; queueId.textContent = `${sourceMeta} · ${String(job.ocr_lang || '').toUpperCase()}`;
                info.append(queueIndex, queueName, queueId);
                const badge = document.createElement('span'); badge.className = `badge ${job.status}`; badge.textContent = statusLabels[job.status] || job.status;
                const badgeIcon = window.VietSubIcons?.create?.(`status-${job.status}`, 'badge-icon');
                if (badgeIcon) badge.prepend(badgeIcon);
                top.append(info, badge); row.appendChild(top);
                const progress = document.createElement('div'); progress.className = 'queue-progress'; progress.setAttribute('role', 'progressbar'); progress.setAttribute('aria-valuemin', '0'); progress.setAttribute('aria-valuemax', '100');
                const progressValue = jobProgressPercent(job); progress.setAttribute('aria-valuenow', String(progressValue)); const bar = document.createElement('i'); bar.style.width = `${progressValue}%`; progress.appendChild(bar); row.appendChild(progress);
                if (job.pipeline && job.pipeline.enabled) {
                    const pLabels = {queued: t('app.cho'), running: t('app.dang_chay_2'), success: t('app.xong'), error: t('app.loi_2'), cancelled: t('app.huy'), pending: t('app.cho_render'), skipped: t('app.bo_qua'), disabled: t('app.tat')};
                    const pipeLine = document.createElement('div');
                    pipeLine.className = 'queue-pipeline-badge';
                    const editState = pLabels[job.pipeline.auto_edit] || job.pipeline.auto_edit || '—';
                    const pubState = job.pipeline.auto_publish && job.pipeline.auto_publish !== 'disabled'
                        ? ` · Publish: ${pLabels[job.pipeline.auto_publish] || job.pipeline.auto_publish}` : '';
                    const presetTag = job.pipeline.preset_name ? `[${job.pipeline.preset_name}] ` : '';
                    pipeLine.textContent = `${presetTag}Auto Edit: ${editState}${pubState}`;
                    row.appendChild(pipeLine);
                }
                if (job.error) { const error = document.createElement('div'); error.className = 'queue-error'; error.textContent = job.error; row.appendChild(error); }
                const actions = document.createElement('div'); actions.className = 'queue-item-actions';
                if (job.status !== 'running') { const remove = document.createElement('button'); remove.className = 'btn-ghost'; remove.textContent = t('app.xoa_ban_ghi'); remove.title = t('app.chi_xoa_ban_ghi_giu'); remove.disabled = bulkDeleteBusy; remove.onclick = () => removeQueueJob(job.id, job.status); actions.appendChild(remove); }
                if (job.status === 'error' || job.status === 'cancelled') { const retry = document.createElement('button'); retry.className = 'btn-secondary'; retry.disabled = bulkDeleteBusy; retry.textContent = job.retry_step === 'translate' ? t('app.chay_lai_buoc_dich') : job.retry_step === 'ocr' ? t('app.chay_lai_tu_ocr') : t('app.chay_lai_tu_video'); retry.onclick = () => retryQueueJob(job.id); actions.appendChild(retry); }
                if (job.needs_edge_login) { const login = document.createElement('button'); login.className = 'btn-ghost'; login.textContent = t('app.mo_browsername_dang_nhap', {browserName}); login.onclick = showEdgeLogin; actions.appendChild(login); }
                if (job.status === 'success' && job.result_ready) { const open = document.createElement('button'); open.className = 'btn-ghost'; open.textContent = t('app.mo_ket_qua'); open.onclick = () => showResult(job.result, true, job.id); actions.appendChild(open); }
                else if ((job.status === 'error' || job.status === 'cancelled') && job.result?.project_dir) { const open = document.createElement('button'); open.className = 'btn-ghost'; open.textContent = t('app.mo_thu_muc_lam_do'); open.onclick = () => openResultPath(job.result.project_dir); actions.appendChild(open); }
                if (job.status === 'success') {
                    actions.appendChild(queueHandoffActions(job));
                    if (job.id === focusHandoffJob) focusHandoff = queueHandoffViews[queueHandoffViews.length - 1].buttons[focusHandoffWorkspace];
                }
                if (actions.children.length) row.appendChild(actions);
                list.appendChild(row);
            });
            if (listIsVisible) {
                if (focusHandoff && !focusHandoff.disabled) focusHandoff.focus({preventScroll: true});
                else focusCheckbox?.focus({preventScroll: true});
            }
        }

        function queueEmptyState() {
            const box = document.createElement('div'); box.className = 'queue-empty';
            const icon = document.createElement('span'); icon.className = 'queue-empty-icon'; icon.setAttribute('aria-hidden', 'true');
            icon.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.4"><rect x="5" y="4" width="14" height="16" rx="2"/><path d="M9 9h6m-6 4h6m-6 4h3"/></svg>';
            const title = document.createElement('strong'); title.textContent = t('app.hang_doi_dang_trong');
            const hint = document.createElement('span'); hint.textContent = t('app.chuan_bi_preview_dau_tien');
            box.append(icon, title, hint);
            return box;
        }

        function queueNoMatch() {
            const box = document.createElement('div'); box.className = 'queue-empty queue-no-match';
            const title = document.createElement('strong'); title.textContent = t('app.khong_co_job_nao_khop');
            const hint = document.createElement('span'); hint.textContent = t('app.thu_tu_khoa_khac_hoac');
            const clear = document.createElement('button'); clear.type = 'button'; clear.className = 'btn-ghost'; clear.textContent = t('app.xoa_bo_loc');
            clear.onclick = clearQueueFilter;
            box.append(title, hint, clear);
            return box;
        }

        function queueFilterActive() { return Boolean(queueFilter.text || queueFilter.status || queueFilter.source); }

        function queueQuery() {
            let query = `offset=${queuePage * QUEUE_PAGE_SIZE}&limit=${QUEUE_PAGE_SIZE}`;
            if (queueFilter.text) query += `&q=${encodeURIComponent(queueFilter.text)}`;
            if (queueFilter.status) query += `&status=${encodeURIComponent(queueFilter.status)}`;
            if (queueFilter.source) query += `&source=${encodeURIComponent(queueFilter.source)}`;
            return query;
        }

        function renderQueueFilter() {
            const active = queueFilterActive();
            byId('queue-filter-bar').hidden = !queueTotal && !active;
            byId('queue-filter-clear').hidden = !active;
            for (const option of byId('queue-filter-status').options) {
                if (option.value) option.textContent = `${statusLabels[option.value] || option.value} (${queueCounts[option.value] || 0})`;
            }
            for (const option of byId('queue-filter-source').options) {
                if (option.value) option.textContent = `${sourceLabels[option.value] || option.value} (${queueSourceCounts[option.value] || 0})`;
            }
            byId('queue-filter-status-text').textContent = active ? t('app.queuematched_queuetotal_job_khop_bo', {queueMatched, queueTotal}) : '';
        }

        // Like a page change, a filter change drops the selection: a job that is not shown is never deleted.
        function setQueueFilter(changes) {
            const next = {...queueFilter, ...changes};
            next.text = String(next.text || '').trim();
            if (next.text === queueFilter.text && next.status === queueFilter.status && next.source === queueFilter.source) return Promise.resolve();
            Object.assign(queueFilter, next);
            // lastQueueSignature too: the same jobs (none, say) still need the view of the new filter.
            queuePage = 0; queueRevision = -1; lastQueueSignature = ''; selectedQueueIds.clear();
            renderQueueFilter();
            return loadQueue();
        }

        function clearQueueFilter() {
            clearTimeout(queueSearchTimer);
            byId('queue-search').value = ''; byId('queue-filter-status').value = ''; byId('queue-filter-source').value = '';
            byId('queue-search').focus();
            return setQueueFilter({text: '', status: '', source: ''});
        }

        function wireQueueFilter() {
            const search = byId('queue-search');
            search.addEventListener('input', () => {
                clearTimeout(queueSearchTimer);
                queueSearchTimer = setTimeout(() => setQueueFilter({text: search.value}), 250);
            });
            search.addEventListener('keydown', event => {
                if (event.key !== 'Enter' && event.key !== 'Escape') return;
                if (event.key === 'Escape') { if (!search.value) return; search.value = ''; }
                event.preventDefault?.();
                clearTimeout(queueSearchTimer);
                return setQueueFilter({text: search.value});
            });
            byId('queue-filter-status').addEventListener('change', () => setQueueFilter({status: byId('queue-filter-status').value}));
            byId('queue-filter-source').addEventListener('change', () => setQueueFilter({source: byId('queue-filter-source').value}));
            byId('queue-filter-clear').onclick = clearQueueFilter;
        }

        function queuePageCount() { return Math.max(1, Math.ceil(queueMatched / QUEUE_PAGE_SIZE)); }

        function renderQueuePager() {
            const pages = queuePageCount();
            byId('queue-pager').hidden = pages <= 1;
            byId('queue-page-label').textContent = queueFilterActive()
                ? t('app.trang_pager_loc', {page: queuePage + 1, pages, matched: queueMatched, total: queueTotal})
                : t('app.trang_pager', {page: queuePage + 1, pages, total: queueTotal});
            byId('queue-page-prev').disabled = queuePage <= 0 || bulkDeleteBusy;
            byId('queue-page-next').disabled = queuePage >= pages - 1 || bulkDeleteBusy;
        }

        // Jobs on other pages are not shown, so a page change drops the selection: nothing unseen is deleted.
        async function showQueuePage(page) {
            const target = Math.min(Math.max(0, page), queuePageCount() - 1);
            if (target === queuePage) return;
            queuePage = target; queueRevision = -1; lastQueueSignature = ''; selectedQueueIds.clear();
            await loadQueue();
        }

        function jobProgressPercent(job) {
            if (job.status === 'running' && liveProgress.jobId === job.id && Number.isFinite(liveProgress.percent)) {
                return Math.max(2, Math.min(99, Math.round(liveProgress.percent)));
            }
            return progressWidth(job.step, job.status);
        }

        function formatEta(seconds) {
            if (!Number.isFinite(seconds) || seconds < 0) return '';
            if (seconds < 60) return t('app.con_duoi_1_phut');
            const minutes = Math.round(seconds / 60);
            if (minutes < 60) return t('app.con_khoang_minutes_phut', {minutes});
            return t('app.con_khoang_minutes_gio_value', {minutes: Math.floor(minutes / 60), value: minutes % 60});
        }

        async function loadQueue() {
            // One request at a time; a call that arrives meanwhile asks again once the current one is back.
            if (queueLoadInFlight) { queueReloadPending = true; return; }
            queueLoadInFlight = true; queueReloadPending = false;
            const epoch = queueEpoch, query = queueQuery();
            byId('queue-list').setAttribute('aria-busy', 'true');
            try {
                // Handle each response on its own, so a failed progress poll never drops a good queue update.
                // While the event stream is up, progress arrives there and is not polled.
                const [queueResult, progressResult] = await Promise.allSettled([
                    fetchJson(`/api/queue?revision=${queueRevision}&${query}`),
                    eventStreamActive ? Promise.resolve() : pollProgress(),
                ]);
                if (queueResult.status === 'fulfilled') {
                    if (epoch !== queueEpoch) return;
                    // The page or the filter changed while this request was out: its jobs belong to another view.
                    if (query !== queueQuery()) { queueReloadPending = true; return; }
                    const data = queueResult.value;
                    queueRevision = Number.isInteger(data.revision) ? data.revision : queueRevision;
                    const matched = Number.isInteger(data.matched) ? data.matched : data.total;
                    const totalsChanged = Number.isInteger(data.total) && (data.total !== queueTotal || matched !== queueMatched
                        || JSON.stringify(data.counts || {}) !== JSON.stringify(queueCounts)
                        || JSON.stringify(data.source_counts || {}) !== JSON.stringify(queueSourceCounts));
                    if (Number.isInteger(data.total)) {
                        queueTotal = data.total; queueMatched = matched; queueCounts = data.counts || {};
                        queueSourceCounts = data.source_counts || {};
                        queuedSourceTypes = Array.isArray(data.queued_sources) ? data.queued_sources : [];
                    }
                    if (typeof data.current_job_id === 'string') queueRunningJobId = data.current_job_id;
                    if (queuePage > 0 && queuePage > queuePageCount() - 1) {
                        // The page emptied (jobs were deleted): show the last page that still has jobs.
                        queuePage = queuePageCount() - 1; queueRevision = -1; queueLoadInFlight = false;
                        return await loadQueue();
                    }
                    if (Array.isArray(data.jobs)) {
                        queueJobs = data.jobs;
                        const signature = JSON.stringify(queueJobs);
                        if (signature !== lastQueueSignature || totalsChanged) { lastQueueSignature = signature; renderQueue(); }
                    } else if (totalsChanged) renderQueue();
                } else {
                    console.warn(queueResult.reason);
                }
                if (progressResult.status === 'rejected') console.warn(progressResult.reason);
            }
            finally {
                queueLoadInFlight = false; byId('queue-list').setAttribute('aria-busy', 'false');
                if (queueReloadPending) { queueReloadPending = false; loadQueue(); }
            }
        }

        function scheduleQueuePolling() {
            const busy = (queueCounts.running || 0) + (queueCounts.queued || 0) > 0;
            // With the event stream up this is only a slow safety net; without it, the old polling pace.
            const delay = eventStreamActive ? 30000 : busy ? 1000 : 4000;
            setTimeout(async () => { await loadQueue(); scheduleQueuePolling(); }, delay);
        }

        // Server-sent events over fetch (EventSource cannot send the API token header).
        function parseEventStream(buffer, onEvent) {
            let rest = buffer.replace(/\r\n/g, '\n');
            let end;
            while ((end = rest.indexOf('\n\n')) >= 0) {
                const frame = rest.slice(0, end); rest = rest.slice(end + 2);
                let name = 'message', data = '';
                for (const line of frame.split('\n')) {
                    if (line.startsWith('event:')) name = line.slice(6).trim();
                    else if (line.startsWith('data:')) data += line.slice(5).trim();
                }
                if (!data) continue;
                try { onEvent(name, JSON.parse(data)); } catch (error) { console.warn(error); }
            }
            return rest;
        }

        function handleStreamEvent(name, data) {
            if (name === 'progress') applyProgress(data);
            else if ((name === 'queue' || name === 'hello') && data.revision !== queueRevision) loadQueue();
        }

        function stopEventStream() {
            clearTimeout(eventStreamRetryTimer);
            eventStreamRetryTimer = null;
            if (eventStreamController) {
                eventStreamController.abort();
                eventStreamController = null;
            }
            eventStreamActive = false;
        }

        async function runEventStream(controller = new AbortController()) {
            if (pageUnloading || controller.signal.aborted) return;
            const managed = eventStreamController === controller;
            if (!managed) eventStreamController = controller;
            try {
                if (window.VietSubToken) await window.VietSubToken.ready;
                if (pageUnloading || controller.signal.aborted) return;
                const response = await fetch(`/api/events?after=${displayedLogCount}&revision=${queueRevision}`,
                    {headers: {'X-VietSub-Token': apiToken(), 'Accept': 'text/event-stream'}, signal: controller.signal});
                if (!response.ok || !response.body) throw new Error(`HTTP ${response.status}`);
                eventStreamActive = true; setConnection(true);
                const reader = response.body.getReader(), decoder = new TextDecoder();
                let buffer = '';
                try {
                    for (;;) {
                        const {value, done} = await reader.read();
                        if (done) break;
                        buffer = parseEventStream(buffer + decoder.decode(value, {stream: true}), handleStreamEvent);
                    }
                } finally {
                    try { reader.cancel()?.catch?.(() => {}); } catch (_) {}
                }
            } finally {
                if (!managed && eventStreamController === controller) eventStreamController = null;
            }
        }

        function startEventStream() {
            if (pageUnloading) return;
            stopEventStream();
            const controller = new AbortController();
            eventStreamController = controller;
            runEventStream(controller).catch(error => {
                if (error?.name !== 'AbortError') console.warn(error);
            }).finally(() => {
                if (eventStreamController === controller) {
                    eventStreamController = null;
                    // The stream ended (server restart, network): poll until it is back.
                    eventStreamActive = false;
                    if (!pageUnloading) eventStreamRetryTimer = setTimeout(startEventStream, 3000);
                }
            });
        }

        window.addEventListener('pagehide', () => {
            pageUnloading = true;
            stopEventStream();
        });
        window.addEventListener('pageshow', event => {
            if (event?.persisted && pageUnloading) {
                pageUnloading = false;
                startEventStream();
            }
        });

        async function startQueue() {
            await runOnce('start-queue', async () => {
                try { await fetchJson('/api/queue/start', {method: 'POST'}); hideResult(); displayedLogCount = 0; progressJobId = ''; byId('console-box').replaceChildren(); await loadQueue(); showToast(t('app.hang_doi_da_bat_dau')); }
                catch (error) { showToast(error.message, 'error'); }
            });
        }

        async function removeQueueJob(id, status = 'queued') {
            if (status !== 'queued' && !window.confirm(t('app.xoa_job_nay_khoi_lich'))) return;
            const rowEl = [...byId('queue-list').children].find(row => row.dataset.jobId === id);
            const effectPoint = window.VietSubVFX?.point(rowEl);
            await runOnce(`remove-${id}`, async () => {
                try {
                    await fetchJson(`/api/queue/${encodeURIComponent(id)}`, {method: 'DELETE'});
                    if (typeof CustomEvent === 'function' && rowEl) document.dispatchEvent?.(new CustomEvent('vietsub:dissolve', {detail: {target: rowEl}}));
                    else window.VietSubVFX?.smoke?.(effectPoint);
                    queueRevision = -1;
                    await loadQueue();
                }
                catch (error) { showToast(error.message, 'error'); }
            });
        }

        async function retryQueueJob(id) {
            const job = queueJobs.find(item => item.id === id);
            if (job?.error_code === 'project_missing' && !window.confirm(
                t('app.khong_tim_thay_file_du')
                + t('app.chay_lai_se_chuan_bi')
            )) return;
            await runOnce(`retry-${id}`, async () => {
                try { await fetchJson(`/api/queue/${encodeURIComponent(id)}/retry`, {method:'POST'}); hideResult(); await loadQueue(); showToast(t('app.job_da_duoc_dua_lai')); }
                catch (error) { showToast(error.message, 'error'); }
            });
        }

        async function showEdgeLogin() {
            try { await fetchJson('/api/edge/show', {method:'POST', timeoutMs: 90000}); showToast(t('app.da_mo_browsername_dang_nhap', {browserName})); }
            catch (error) { showToast(error.message, 'error'); }
        }

        function clearFinished() {
            setQueueSelection('finished');
            openBulkDelete();
        }

        async function cancelJob() {
            const button = byId('cancel-btn'); button.disabled = true; setButtonCaption(button, t('app.dang_huy'));
            cancellingJobId = queueJobs.find(job => job.status === 'running')?.id || queueRunningJobId || '';
            try {
                await fetchJson('/api/cancel', {method:'POST'});
                if (typeof CustomEvent === 'function') document.dispatchEvent?.(new CustomEvent('vietsub:dissolve', {detail: {target: button}}));
                showToast(t('app.da_gui_yeu_cau_huy'));
            }
            catch (error) { cancellingJobId = ''; button.disabled = false; setButtonCaption(button, t('app.huy_job')); showToast(error.message, 'error'); }
        }

        function updateSteps(step, status) {
            const activeIndex = stepIndex[step] ?? 0;
            steps.forEach((name, index) => {
                const item = byId(`step-${name}`);
                item.className = index < activeIndex || status === 'success' ? 'step completed' : index === activeIndex ? `step ${status === 'error' || status === 'cancelled' ? 'error' : 'active'}` : 'step';
            });
            byId('workflow-progress').setAttribute('aria-valuenow', String(progressWidth(step, status)));
            const captions = {resolve:t('app.dang_giai_ma_link'),download:t('app.dang_chuan_bi_video'),ocr:t('app.videocr_dang_quet'),translate:t('app.translationprovidername_dang_dich', {translationProviderName}),done:t('app.da_hoan_tat')};
            const errorCaptions = {resolve:t('app.loi_giai_ma_link'),download:t('app.loi_chuan_bi_video'),ocr:t('app.videocr_bi_loi'),translate:t('app.dich_bang_translationprovidername_bi_loi', {translationProviderName}),done:t('app.hoan_tat_khong_hop_le')};
            byId('process-caption').textContent = status === 'cancelled' ? t('app.job_da_huy') : status === 'error' ? errorCaptions[step] || t('app.job_bi_loi') : captions[step] || t('app.san_sang');
        }

        function classifyLogLevel(text) {
            const value = String(text || '');
            if (value.includes('[VideOCR]')) return {level: 'ocr', tag: 'OCR'};
            if (value.includes('[!]') || /\b(error|traceback|exception|failed)\b/i.test(value)) return {level: 'error', tag: 'ERR'};
            if (/(\[warn\]|⚠|\bwarn(ing)?\b|\bcaptcha\b|\bretry\b|\btimeout\b)/i.test(value)) return {level: 'warn', tag: 'WARN'};
            if (value.includes('Success') || value.includes('[OK]') || value.includes('✓')) return {level: 'success', tag: 'OK'};
            return {level: 'info', tag: 'INFO'};
        }

        function addLog(text) {
            const line = document.createElement('div');
            const {level, tag} = classifyLogLevel(text);
            line.className = `log-line ${level}`;
            line.dataset.logLevel = level;
            line.dataset.logTag = tag;
            line.textContent = text; byId('console-box').appendChild(line);
            while (byId('console-box').children.length > 500) byId('console-box').firstChild.remove();
            byId('console-box').scrollTop = byId('console-box').scrollHeight;
        }

        // Show the real progress of the running job: its bar in the queue and the remaining time.
        function showLiveProgress(data) {
            const live = data.status === 'running' && data.progress ? data.progress : null;
            liveProgress = {jobId: live ? data.job_id || '' : '', percent: live ? live.percent : null, etaSeconds: live ? live.eta_seconds : null};
            if (!live) return;
            const caption = byId('process-caption');
            const base = caption.textContent.split(' · ')[0];
            caption.textContent = [base, Number.isFinite(live.percent) ? `${Math.round(live.percent)}%` : '', formatEta(live.eta_seconds)].filter(Boolean).join(' · ');
            const row = [...byId('queue-list').children].find(item => item.dataset?.jobId === liveProgress.jobId);
            const bar = row?.querySelector('.queue-progress');
            if (bar?.firstChild) {
                const value = jobProgressPercent({id: liveProgress.jobId, status: 'running', step: data.step});
                bar.setAttribute('aria-valuenow', String(value)); bar.firstChild.style.width = `${value}%`;
            }
        }

        // One progress snapshot, from the event stream or from a poll. Returns false when the job changed
        // and the snapshot does not start at that job's first log line (the caller then asks again from 0).
        function applyProgress(data) {
            if (data.job_id && data.job_id !== progressJobId) {
                hideResult(); progressJobId = data.job_id; byId('console-box').replaceChildren();
                const fromStart = (data.next_log_index ?? 0) - (data.logs || []).length <= (data.log_base_index ?? 0);
                displayedLogCount = 0;
                if (!fromStart) return false;
            }
            (data.logs || []).forEach(addLog); displayedLogCount = data.next_log_index ?? displayedLogCount;
            // A preview download has its own panel; otherwise the live download belongs to the job.
            if (!downloadWatchTimer) renderDownloadProgress(data.download, 'job');
            if (data.status !== 'idle') updateSteps(data.step, data.status);
            showLiveProgress(data);
            if (data.status === 'success' && data.result_ready) showResult(data.result, false, data.job_id || progressJobId);
            else if (['running', 'error', 'cancelled'].includes(data.status)) hideResult();
            window.VietSubWorkbench?.progressChanged(data);
            return true;
        }

        async function pollProgress() {
            const epoch = queueEpoch;
            try {
                const data = await fetchJson(`/api/progress?after=${displayedLogCount}`);
                if (epoch !== queueEpoch) return;
                if (!applyProgress(data)) return pollProgress();
                pollFailureCount = 0;
            } catch (error) {
                pollFailureCount += 1;
                if (pollFailureCount >= 3) byId('process-caption').textContent = t('app.mat_ket_noi_cuc_bo');
                throw error;
            }
        }

        function hideResult() {
            resultOpenPath = ''; visibleResult = null; resultJobId = '';
            refreshHandoffViews();
            byId('res-video').textContent = ''; byId('res-thumbnail').textContent = ''; byId('res-thumbnail-row').hidden = true; byId('res-raw').textContent = ''; byId('res-vi').textContent = ''; byId('res-publish').textContent = ''; byId('res-publish-row').hidden = true;
            byId('result-box').hidden = true;
            window.VietSubWorkbench?.resultHidden();
        }

        function showResult(result, scroll = false, jobId = '') {
            visibleResult = result;
            resultJobId = findResultJobId(result, jobId || progressJobId);
            refreshHandoffViews();
            resultOpenPath = result.project_dir || result.translated_srt || '';
            byId('result-title').textContent = t('app.value_da_san_sang', {value: result.project_name || t('app.bo_file')});
            byId('res-video').textContent = result.source_video_deleted === true ? t('app.da_don_video_nguon_phu') : result.video || ''; byId('res-thumbnail').textContent = result.thumbnail || ''; byId('res-thumbnail-row').hidden = !result.thumbnail; byId('res-raw').textContent = result.raw_srt || ''; byId('res-vi').textContent = result.translated_srt || '';
            byId('res-publish').textContent = result.publish_metadata || '';
            byId('res-publish-row').hidden = !result.publish_metadata;
            byId('result-box').hidden = false;
            if (window.VietSubWorkbench) window.VietSubWorkbench.resultShown(result, scroll);
            else if (scroll) byId('result-box').scrollIntoView({behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth', block:'center'});
        }

        async function openResult() {
            await openResultPath(resultOpenPath);
        }

        async function openResultPath(path) {
            if (!path) return;
            try { await fetchJson('/api/open-folder', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({path})}); }
            catch (error) { showToast(error.message, 'error'); }
        }

        // The browser opens on demand (Notebook, a download that needs it, a login button),
        // so "not open yet" is the normal idle state, not an error.
        async function checkEdge() {
            try {
                const data = await fetchJson('/api/check-edge');
                if (data.browser && data.browser !== browserName) applyBrowserName(data.browser);
                byId('edge-pill').className = data.connected ? 'status-pill ready' : 'status-pill';
                byId('edge-pill-text').textContent = data.connected ? t('app.browsername_san_sang', {browserName}) : t('app.browsername_chua_mo', {browserName});
            }
            catch (_) {}
        }

        // Every label that names the automation browser follows the choice in Settings.
        function applyBrowserName(name) {
            browserName = String(name || '').trim() || 'Chrome';
            byId('source-sessions-intro').textContent = t('app.moi_nen_tang_chi_can', {browserName});
            byId('show-edge-btn').textContent = t('app.mo_gemini_tren_browsername_de', {browserName});
        }

        function updateBrowserSettingsUI(data = null) {
            const kind = byId('setting-browser-kind').value || 'chrome';
            byId('browser-path-field').hidden = kind !== 'custom';
            if (!data) return;
            const where = data.browser_profile_dir ? t('app.profile_rieng_browser_profile_dir', {browser_profile_dir: data.browser_profile_dir}) : '';
            const missing = data.browser_executable ? '' : (kind === 'custom'
                ? t('app.hay_chon_file_exe_cua')
                : t('app.chua_tim_thay_value_tren', {value: data.browser_label || t('app.trinh_duyet_nay')}));
            byId('browser-help').textContent = t('app.app_mo_trinh_duyet_nay', {where, missing});
        }

        function applyBrowserSettings(data) {
            if (!data || !data.browser_kind) return;
            byId('setting-browser-kind').value = data.browser_kind;
            byId('setting-browser-path').value = data.browser_path || '';
            applyBrowserName(data.browser_short_label);
            updateBrowserSettingsUI(data);
        }

        async function chooseBrowserExecutable() {
            const api = window.pywebview && window.pywebview.api;
            if (!api || typeof api.choose_browser_executable !== 'function') {
                showToast(t('app.hay_dan_duong_dan_day'), 'error');
                byId('setting-browser-path').focus();
                return;
            }
            try {
                const path = await api.choose_browser_executable();
                if (!path) return;
                byId('setting-browser-path').value = path;
                clearTimeout(saveSettingsTimer);
                await saveSettingsNow();
            } catch (error) { showToast(error.message || String(error), 'error'); }
        }

        function updateApiKeyHelp() {
            const help = byId('api-key-help');
            help.textContent = translationApiKeySet
                ? t('app.api_key_da_duoc_ma')
                : t('app.chua_luu_api_key_deepseek');
            byId('clear-api-key-btn').disabled = !translationApiKeySet;
            byId('setting-api-key').placeholder = translationApiKeySet ? t('app.api_key_da_luu') : t('app.nhap_api_key');
        }

        function updateTranslationProviderUI(applyPreset = false) {
            const provider = byId('setting-translation-provider').value;
            const usesNotebook = provider === 'notebook';
            translationProviderName = {notebook: 'Gemini', deepseek: 'DeepSeek API', openrouter: 'OpenRouter'}[provider] || t('app.api_dich');
            // The browser settings stay visible for every provider: downloads use the browser too.
            byId('notebook-settings').hidden = !usesNotebook;
            byId('api-translation-settings').hidden = usesNotebook;
            if (applyPreset && !usesNotebook) {
                const previousPreset = translationProviderPresets[lastTranslationProvider] || {};
                const nextPreset = translationProviderPresets[provider] || {};
                const baseInput = byId('setting-api-base-url');
                const modelInput = byId('setting-api-model');
                if (!baseInput.value.trim() || baseInput.value.trim() === (previousPreset.base_url || '')) {
                    baseInput.value = nextPreset.base_url || '';
                }
                if (!modelInput.value.trim() || modelInput.value.trim() === (previousPreset.model || '')) {
                    modelInput.value = nextPreset.model || '';
                }
            }
            lastTranslationProvider = provider;
        }

        async function loadSettings() {
            try {
                const data = await fetchJson('/api/settings');
                byId('setting-notebook').value = data.notebook_url || ''; byId('setting-output').value = data.output_dir || '';
                translationProviderPresets = data.translation_provider_presets || {};
                byId('setting-translation-provider').value = data.translation_provider || 'notebook';
                lastTranslationProvider = byId('setting-translation-provider').value;
                byId('setting-api-base-url').value = data.translation_api_base_url || '';
                byId('setting-api-model').value = data.translation_api_model || '';
                defaultTranslationInstructions = data.translation_default_instructions || '';
                translationInstructionPresets = data.translation_instruction_presets || {};
                renderTranslationPresets();
                byId('setting-translation-instructions').value = data.translation_instructions || defaultTranslationInstructions;
                byId('setting-api-key').value = '';
                translationApiKeySet = Boolean(data.translation_api_key_set);
                updateTranslationProviderUI(false);
                updateApiKeyHelp();
                byId('setting-output').placeholder = data.default_output_dir || 'Documents\\VietSub Studio';
                const syncWarning = data.output_dir_synced ? t('app.thu_muc_nay_dang_duoc') : '';
                byId('output-help').textContent = t('app.de_trong_se_luu_tai', {default_output_dir: data.default_output_dir, syncWarning});
                paintVideocrPath(data);
                byId('setting-crop').value = data.crop_coords ? JSON.stringify(data.crop_coords) : t('app.toan_khung_hinh');
                window.VietSubWorkbench?.syncDefaultCropBadges?.(data.crop_coords);
                byId('ocr-lang').value = data.ocr_lang || 'ch';
                sourceSessionSites = Array.isArray(data.source_session_sites) ? data.source_session_sites : [];
                sourceCookiesSet = data.source_cookies_set || {};
                renderSourceCookieSites();
                byId('setting-cookies-file').value = data.cookies_file || '';
                byId('setting-ocr-speed').value = data.ocr_model_mode || 'auto';
                byId('setting-frames-skip').value = data.ocr_frames_to_skip == null ? '' : String(data.ocr_frames_to_skip);
                byId('setting-edge-background').checked = data.edge_background !== false;
                byId('setting-check-updates').checked = data.check_updates_on_start !== false;
                byId('setting-update-prereleases').checked = data.update_include_prereleases === true;
                byId('setting-ui-language').value = window.VietSubI18n?.language() || 'vi';
                saveRequestedLanguage(data.ui_language);
                byId('setting-auto-delete-source-video').checked = data.auto_delete_source_video === true;
                byId('setting-generate-publish-metadata').checked = data.generate_publish_metadata === true;
                if (byId('queue-auto-edit')) {
                    const autoEdit = data.auto_edit_after_translate === true;
                    byId('queue-auto-edit').checked = autoEdit;
                    if (byId('queue-auto-publish')) {
                        byId('queue-auto-publish').checked = autoEdit && data.auto_queue_publish === true;
                        byId('queue-auto-publish').disabled = !autoEdit;
                    }
                }
                window.VietSubWorkbench?.applySettings(data);
                applyBrowserSettings(data);
                const shortcutButton = byId('create-shortcut-btn');
                shortcutButton.disabled = !data.desktop_shortcut_supported;
                shortcutButton.textContent = data.desktop_shortcut_exists ? t('app.tao_lai_shortcut_ngoai_desktop') : t('app.tao_shortcut_ngoai_desktop');
                byId('shortcut-help').textContent = data.desktop_shortcut_supported
                    ? t('app.shortcut_giup_mo_app_ngay')
                    : t('app.nut_nay_hoat_dong_trong');
            } catch (error) { showToast(error.message, 'error'); }
        }

        async function exportDiagnostics() {
            const help = byId('export-diagnostics-help');
            try {
                const data = await fetchJson('/api/diagnostics/export', {method: 'POST', body: JSON.stringify({reveal: true})});
                help.textContent = t('app.da_tao_path_hay_xem', {path: data.path});
                showToast(t('app.da_tao_goi_chan_doan'));
            } catch (error) { showToast(error.message, 'error'); }
        }

        async function createDesktopShortcut() {
            try {
                await fetchJson('/api/shortcut', {method:'POST'});
                showToast(t('app.da_tao_shortcut_vietsub_studio'));
                await loadSettings();
            } catch (error) { showToast(error.message, 'error'); }
        }

        // The page runs in one language. Switching loads it again with ?lang=, and that page saves the choice,
        // so staying on the page (the browser asks when there is unsaved work) leaves everything as it was.
        function switchLanguage(language) {
            const current = window.VietSubI18n?.language() || 'vi';
            byId('setting-ui-language').value = current;
            if (!language || language === current || !window.location) return;
            const url = new URL(window.location.href);
            url.searchParams.set('lang', language);
            window.location.assign(url.toString());
        }

        function saveRequestedLanguage(saved) {
            if (!window.location || !window.history) return;
            const url = new URL(window.location.href), requested = url.searchParams.get('lang');
            if (!requested) return;
            url.searchParams.delete('lang');
            window.history.replaceState(null, '', `${url.pathname}${url.search}${url.hash}`);
            if (requested !== window.VietSubI18n?.language() || requested === saved) return;
            fetchJson('/api/settings', {method: 'POST', body: JSON.stringify({ui_language: requested})})
                .catch(error => showToast(error.message, 'error'));
        }

        let saveSettingsTimer = null;
        async function saveSettingsNow(options = {}) {
            try {
                const provider = byId('setting-translation-provider').value;
                const payload = {translation_provider:provider, translation_instructions:byId('setting-translation-instructions').value.trim(), notebook_url:byId('setting-notebook').value.trim(), output_dir:byId('setting-output').value.trim(), ocr_lang:byId('ocr-lang').value, ocr_model_mode:byId('setting-ocr-speed').value, ocr_frames_to_skip:byId('setting-frames-skip').value === '' ? null : Number(byId('setting-frames-skip').value), edge_background:byId('setting-edge-background').checked, check_updates_on_start:byId('setting-check-updates').checked, update_include_prereleases:byId('setting-update-prereleases').checked === true};
                payload.auto_delete_source_video = byId('setting-auto-delete-source-video').checked === true;
                payload.generate_publish_metadata = byId('setting-generate-publish-metadata').checked === true;
                if (byId('queue-auto-edit')) {
                    payload.auto_edit_after_translate = byId('queue-auto-edit').checked === true;
                    payload.auto_queue_publish = payload.auto_edit_after_translate && byId('queue-auto-publish')?.checked === true;
                }
                if (provider !== 'notebook') {
                    payload.translation_api_base_url = byId('setting-api-base-url').value.trim();
                    payload.translation_api_model = byId('setting-api-model').value.trim();
                    const apiKey = byId('setting-api-key').value.trim();
                    if (apiKey) payload.translation_api_key = apiKey;
                }
                if (options.clearApiKey) payload.translation_api_key = null;
                const browserKind = byId('setting-browser-kind').value || 'chrome';
                const browserPath = byId('setting-browser-path').value.trim();
                // A custom browser is saved once its .exe is set; until then the previous browser stays in use.
                if (browserKind !== 'custom') payload.browser_kind = browserKind;
                else if (browserPath) { payload.browser_kind = 'custom'; payload.browser_path = browserPath; }
                const saved = await fetchJson('/api/settings', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
                if (payload.browser_kind) {
                    const previousBrowser = browserName;
                    applyBrowserSettings(saved);
                    if (browserName !== previousBrowser) { checkEdge(); loadSourceSessions(); }
                }
                if (payload.translation_api_key) byId('setting-api-key').value = '';
                // Keys are stored per provider and API host, so the server says whether
                // the provider selected now has one.
                if (typeof saved.translation_api_key_set === 'boolean') translationApiKeySet = saved.translation_api_key_set;
                else if (payload.translation_api_key) translationApiKeySet = true;
                else if (options.clearApiKey) translationApiKeySet = false;
                updateApiKeyHelp();
                if (!options.silent) {
                    showToast(t('app.da_luu_thiet_lap'));
                    if (typeof CustomEvent === 'function') document.dispatchEvent?.(new CustomEvent('vietsub:saved', {detail: {target: byId('settings-drawer')}}));
                }
                loadHealth();
            } catch (error) {
                showToast(error.message, 'error');
                if (options.throwOnError) throw error;
            }
        }

        function saveSettings() {
            clearTimeout(saveSettingsTimer);
            saveSettingsTimer = setTimeout(saveSettingsNow, 250);
        }

        function renderTranslationPresets() {
            const select = byId('setting-translation-preset');
            const previous = select.value;
            select.replaceChildren();
            Object.entries(translationInstructionPresets).forEach(([key, preset]) => {
                const option = document.createElement('option');
                option.value = key;
                option.textContent = preset.label || key;
                select.appendChild(option);
            });
            if (previous && translationInstructionPresets[previous]) select.value = previous;
            byId('apply-translation-preset-btn').disabled = !select.options.length;
        }

        async function applyTranslationPreset() {
            const preset = translationInstructionPresets[byId('setting-translation-preset').value];
            if (!preset) return;
            const textarea = byId('setting-translation-instructions');
            const current = textarea.value.trim();
            const isKnownPreset = Object.values(translationInstructionPresets).some(item => item.instructions === current);
            if (current && !isKnownPreset && !window.confirm(t('app.thay_noi_dung_cach_dich'))) return;
            textarea.value = preset.instructions;
            clearTimeout(saveSettingsTimer);
            await saveSettingsNow({silent: true});
            showToast(t('app.da_nap_mau_label', {label: preset.label}));
        }

        async function resetTranslationInstructions() {
            byId('setting-translation-instructions').value = defaultTranslationInstructions;
            clearTimeout(saveSettingsTimer);
            await saveSettingsNow();
        }

        function currentGlossaryProfile() {
            const profiles = Array.isArray(glossaryStore?.profiles) ? glossaryStore.profiles : [];
            const selectedId = byId('setting-glossary-select')?.value || glossaryStore?.active_id || 'default';
            return profiles.find(item => item.id === selectedId) || profiles[0] || {id: 'default', name: t('app.mac_dinh'), style_note: '', entries: []};
        }

        function createGlossaryEntryRow(entry = {}) {
            const row = document.createElement('div');
            row.className = 'glossary-entry-row';
            const src = document.createElement('input');
            src.type = 'text'; src.className = 'text-input'; src.maxLength = 120;
            src.placeholder = t('app.thuat_ngu_goc'); src.value = entry.source || ''; src.dataset.glossaryField = 'source';
            src.setAttribute('aria-label', t('app.thuat_ngu_goc'));
            const tgt = document.createElement('input');
            tgt.type = 'text'; tgt.className = 'text-input'; tgt.maxLength = 120;
            tgt.placeholder = t('app.ban_dich_chuan'); tgt.value = entry.target || ''; tgt.dataset.glossaryField = 'target';
            tgt.setAttribute('aria-label', t('app.ban_dich_chuan'));
            const note = document.createElement('input');
            note.type = 'text'; note.className = 'text-input'; note.maxLength = 120;
            note.placeholder = t('app.ghi_chu_tuy_chon'); note.value = entry.note || ''; note.dataset.glossaryField = 'note';
            note.setAttribute('aria-label', t('app.ghi_chu_thuat_ngu'));
            const remove = document.createElement('button');
            remove.type = 'button'; remove.className = 'btn-ghost glossary-entry-remove';
            remove.textContent = t('app.text'); remove.title = t('app.xoa_muc_thuat_ngu_nay'); remove.dataset.glossaryRemove = '1';
            remove.setAttribute('aria-label', t('app.xoa_muc_thuat_ngu'));
            row.append(src, tgt, note, remove);
            return row;
        }

        function renderGlossaryEditor(profile) {
            const nameInput = byId('setting-glossary-name');
            const styleInput = byId('setting-glossary-style');
            const list = byId('setting-glossary-entries');
            const deleteBtn = byId('setting-glossary-delete-btn');
            if (!nameInput || !styleInput || !list) return;
            nameInput.value = profile.name || '';
            styleInput.value = profile.style_note || '';
            if (deleteBtn) deleteBtn.disabled = profile.id === 'default';
            const entries = Array.isArray(profile.entries) ? profile.entries : [];
            const rows = entries.map(entry => createGlossaryEntryRow(entry));
            list.replaceChildren(...rows);
        }

        function renderGlossaryStore(data) {
            if (data && Array.isArray(data.profiles) && data.profiles.length) {
                glossaryStore = {active_id: data.active_id || data.profiles[0].id, profiles: data.profiles};
            }
            const select = byId('setting-glossary-select');
            if (!select) return;
            const nodes = glossaryStore.profiles.map(profile => {
                const option = document.createElement('option');
                option.value = profile.id;
                const count = Array.isArray(profile.entries) ? profile.entries.length : 0;
                option.textContent = `${profile.name}${count ? t('app.count_muc', {count}) : ''}`;
                return option;
            });
            select.replaceChildren(...nodes);
            select.value = glossaryStore.active_id;
            renderGlossaryEditor(currentGlossaryProfile());
            document.dispatchEvent(new CustomEvent('vietsub:glossaries-updated', {detail: glossaryStore}));
        }

        async function loadGlossaries() {
            if (!byId('setting-glossary-select')) return;
            const sequence = ++glossaryLoadSequence;
            const status = byId('setting-glossary-status');
            if (status) status.textContent = t('app.dang_nap_tu_dien');
            try {
                const data = await fetchJson('/api/glossaries');
                if (sequence !== glossaryLoadSequence) return;
                glossariesLoaded = true;
                renderGlossaryStore(data);
                if (status) status.textContent = t('app.count_bo_tu_dien', {count: glossaryStore.profiles.length});
            } catch (error) {
                if (sequence !== glossaryLoadSequence) return;
                if (status) status.textContent = error.message;
            }
        }

        async function activateGlossary(id) {
            if (!id) return;
            await runOnce('glossary-crud', async () => {
                const status = byId('setting-glossary-status');
                try {
                    const data = await fetchJson('/api/glossaries/active', {method: 'POST', body: JSON.stringify({active_id: id})});
                    glossaryLoadSequence += 1;
                    glossariesLoaded = true;
                    renderGlossaryStore(data);
                    if (status) status.textContent = t('app.da_chuyen_bo_tu_dien');
                    showToast(t('app.dang_dung_bo_tu_dien', {currentGlossaryProfile: currentGlossaryProfile().name}));
                } catch (error) {
                    if (status) status.textContent = error.message;
                    showToast(error.message, 'error');
                }
            });
        }

        async function exportGlossaries() {
            const status = byId('setting-glossary-status');
            try {
                const data = await fetchJson('/api/glossaries/export', {method: 'POST', body: '{}'});
                if (status) status.textContent = t('app.da_xuat_profiles_bo_tu', {profiles: data.profiles, path: data.path});
                showToast(t('app.da_xuat_tu_dien_ra'));
            } catch (error) { showToast(error.message, 'error'); }
        }

        async function importGlossariesFromFile(file) {
            if (!file) return;
            const status = byId('setting-glossary-status');
            try {
                if (file.size > 1024 * 1024) throw new Error(t('app.file_qua_lon_ban_xuat'));
                let payload;
                try { payload = JSON.parse(await file.text()); }
                catch (_) { throw new Error(t('app.file_khong_phai_json_hop')); }
                const data = await fetchJson('/api/glossaries/import', {method: 'POST', body: JSON.stringify(payload)});
                glossaryLoadSequence += 1;
                glossariesLoaded = true;
                renderGlossaryStore(data.glossaries);
                const names = data.imported.map(item => item.name).join(', ');
                if (status) status.textContent = t('app.da_nhap_count_bo_tu', {count: data.imported.length, names});
                showToast(t('app.da_nhap_count_bo_tu_2', {count: data.imported.length}));
            } catch (error) { showToast(error.message, 'error'); }
        }

        async function createGlossaryProfile() {
            await runOnce('glossary-crud', async () => {
                const profiles = glossaryStore.profiles || [];
                let idx = profiles.length + 1;
                let candidate = t('app.bo_tu_dien_idx', {idx});
                while (profiles.some(item => item.name === candidate)) { idx += 1; candidate = t('app.bo_tu_dien_idx', {idx}); }
                try {
                    const data = await fetchJson('/api/glossaries', {
                        method: 'POST',
                        body: JSON.stringify({name: candidate, style_note: '', entries: [], activate: true}),
                    });
                    glossaryLoadSequence += 1;
                    glossariesLoaded = true;
                    renderGlossaryStore(data);
                    const nameInput = byId('setting-glossary-name');
                    if (nameInput) { nameInput.focus(); nameInput.select?.(); }
                    showToast(t('app.da_tao_bo_tu_dien', {candidate}));
                } catch (error) {
                    showToast(error.message, 'error');
                }
            });
        }

        async function saveCurrentGlossary() {
            await runOnce('glossary-crud', async () => {
                const profile = currentGlossaryProfile();
                const name = (byId('setting-glossary-name')?.value || '').trim();
                const styleNote = (byId('setting-glossary-style')?.value || '').trim();
                const list = byId('setting-glossary-entries');
                if (!name) { showToast(t('app.ten_bo_tu_dien_khong'), 'error'); return; }
                const entries = [];
                for (const row of (list?.children || [])) {
                    const inputs = [...(row.querySelectorAll?.('input[data-glossary-field]') || row.children || [])];
                    const byField = {};
                    for (const input of inputs) if (input.dataset?.glossaryField) byField[input.dataset.glossaryField] = (input.value || '').trim();
                    if (!byField.source && !byField.target && !byField.note) continue;
                    if (!byField.source || !byField.target) {
                        showToast(t('app.moi_dong_thuat_ngu_can'), 'error');
                        return;
                    }
                    entries.push({source: byField.source, target: byField.target, note: byField.note || ''});
                }
                const status = byId('setting-glossary-status');
                try {
                    const data = await fetchJson(`/api/glossaries/${encodeURIComponent(profile.id)}`, {
                        method: 'PUT',
                        body: JSON.stringify({name, style_note: styleNote, entries}),
                    });
                    glossaryLoadSequence += 1;
                    glossariesLoaded = true;
                    renderGlossaryStore(data);
                    if (status) status.textContent = t('app.da_luu_tu_dien');
                    showToast(t('app.da_luu_bo_tu_dien', {name, count: entries.length}));
                } catch (error) {
                    if (status) status.textContent = error.message;
                    showToast(error.message, 'error');
                }
            });
        }

        async function deleteCurrentGlossary() {
            const profile = currentGlossaryProfile();
            if (!profile || profile.id === 'default') return;
            if (!window.confirm(t('app.xoa_bo_tu_dien_name', {name: profile.name}))) return;
            await runOnce('glossary-crud', async () => {
                try {
                    const data = await fetchJson(`/api/glossaries/${encodeURIComponent(profile.id)}`, {method: 'DELETE'});
                    glossaryLoadSequence += 1;
                    glossariesLoaded = true;
                    renderGlossaryStore(data);
                    showToast(t('app.da_xoa_bo_tu_dien', {name: profile.name}));
                } catch (error) {
                    showToast(error.message, 'error');
                }
            });
        }

        function currentChannelPreset() {
            const presets = Array.isArray(channelPresetsStore?.presets) ? channelPresetsStore.presets : [];
            const selectedId = byId('setting-preset-select')?.value || channelPresetsStore?.active_id || '';
            return presets.find(item => item.id === selectedId) || null;
        }

        function updatePresetPublicConfirmVisibility() {
            const row = byId('setting-preset-public-confirm-row');
            if (!row) return;
            const isPublicAuto = byId('setting-preset-visibility')?.value === 'public' && byId('setting-preset-upload-mode')?.value === 'auto';
            row.hidden = !isPublicAuto;
            if (!isPublicAuto && byId('setting-preset-confirm-public-auto')) byId('setting-preset-confirm-public-auto').checked = false;
        }

        function syncPresetGlossaryDropdown(chosenId) {
            const select = byId('setting-preset-glossary');
            if (!select) return;
            const target = chosenId ?? (presetGlossaryTouched
                ? (select.value || presetGlossaryDesired || 'default')
                : (currentChannelPreset()?.glossary_id || presetGlossaryDesired || 'default'));
            const profiles = Array.isArray(glossaryStore?.profiles) && glossaryStore.profiles.length
                ? glossaryStore.profiles : [{id: 'default', name: t('app.mac_dinh')}];
            const nodes = profiles.map(p => {
                const opt = document.createElement('option');
                opt.value = p.id; opt.textContent = p.name;
                return opt;
            });
            select.replaceChildren(...nodes);
            select.value = profiles.some(p => p.id === target) ? target : 'default';
        }

        function renderPresetUploaderProfiles(selectedIds = []) {
            const container = byId('setting-preset-profiles');
            if (!container) return;
            if (!presetUploaderProfilesLoaded) {
                container.dataset.profilesLoaded = 'false';
                const notice = document.createElement('small');
                notice.textContent = presetUploaderProfilesFailed
                    ? t('app.khong_nap_duoc_danh_sach')
                    : t('app.dang_nap_danh_sach_tai');
                container.replaceChildren(notice);
                return;
            }
            container.dataset.profilesLoaded = 'true';
            const selected = new Set(Array.isArray(selectedIds) ? selectedIds : []);
            if (!presetUploaderProfiles.length) {
                const empty = document.createElement('small');
                empty.textContent = t('app.chua_co_tai_khoan_publish');
                container.replaceChildren(empty);
                return;
            }
            const nodes = presetUploaderProfiles.map(profile => {
                const label = document.createElement('label');
                label.className = 'preset-profile-check';
                const cb = document.createElement('input');
                cb.type = 'checkbox'; cb.value = profile.id; cb.checked = selected.has(profile.id);
                cb.dataset.presetProfile = profile.id;
                const span = document.createElement('span');
                span.textContent = `${profile.name} (${String(profile.platform || '').toUpperCase()})`;
                label.append(cb, span);
                return label;
            });
            container.replaceChildren(...nodes);
        }

        function renderChannelPresetEditor(preset) {
            const hasPreset = Boolean(preset);
            presetEditorDraft = hasPreset ? JSON.parse(JSON.stringify(preset.editor_options || {})) : null;
            presetGlossaryDesired = preset?.glossary_id || 'default';
            presetGlossaryTouched = false;
            if (byId('setting-preset-delete-btn')) byId('setting-preset-delete-btn').disabled = !hasPreset;
            if (byId('setting-preset-apply-btn')) byId('setting-preset-apply-btn').disabled = !hasPreset;
            if (byId('setting-preset-save-btn')) byId('setting-preset-save-btn').disabled = !hasPreset;
            if (byId('setting-preset-capture-btn')) byId('setting-preset-capture-btn').disabled = !hasPreset;
            if (byId('setting-preset-watermark-file')) byId('setting-preset-watermark-file').disabled = !hasPreset;
            if (byId('setting-preset-name')) byId('setting-preset-name').value = preset?.name || '';
            if (byId('setting-preset-desc')) byId('setting-preset-desc').value = preset?.description || '';
            syncPresetGlossaryDropdown(presetGlossaryDesired);
            const opts = preset?.editor_options || {};
            if (byId('setting-preset-reframe')) byId('setting-preset-reframe').value = opts.reframe || 'original';
            if (byId('setting-preset-mask-mode')) byId('setting-preset-mask-mode').value = opts.mask_mode || 'boxblur';
            if (byId('setting-preset-sub-anim')) byId('setting-preset-sub-anim').value = opts.subtitle_animation || 'static';
            if (byId('setting-preset-sub-highlight')) byId('setting-preset-sub-highlight').value = opts.subtitle_highlight_color || '#ffd54a';
            if (byId('setting-preset-sub-max-words')) byId('setting-preset-sub-max-words').value = String(opts.subtitle_max_words_per_chunk || 4);
            if (byId('setting-preset-banner')) byId('setting-preset-banner').value = opts.banner_text || '';
            const pub = preset?.publish_defaults || {};
            if (byId('setting-preset-upload-mode')) byId('setting-preset-upload-mode').value = pub.upload_mode || 'assisted';
            if (byId('setting-preset-visibility')) byId('setting-preset-visibility').value = pub.visibility || 'private';
            if (byId('setting-preset-confirm-public-auto')) byId('setting-preset-confirm-public-auto').checked = pub.confirm_public_auto === true;
            updatePresetPublicConfirmVisibility();
            renderPresetUploaderProfiles(pub.profile_ids || []);
            if (byId('setting-preset-watermark-status')) {
                byId('setting-preset-watermark-status').textContent = !hasPreset ? t('app.luu_ho_so_truoc_khi')
                    : opts.watermark_path ? t('app.da_gan_logo_png_rieng') : t('app.chua_gan_logo_png_rieng');
            }
            const warnings = (hasPreset && channelPresetsStore.resolved_warnings?.[preset.id]) || [];
            if (byId('setting-preset-warnings')) byId('setting-preset-warnings').textContent = warnings.join(' ');
        }

        function renderChannelPresetsStore(data, {preserveFormForId = ''} = {}) {
            if (data && Array.isArray(data.presets)) {
                channelPresetsStore = {
                    active_id: data.active_id || '',
                    presets: data.presets,
                    resolved_warnings: data.resolved_warnings || {},
                };
            }
            const presets = channelPresetsStore.presets || [];
            const qSelect = byId('queue-channel-preset');
            if (qSelect) {
                const qNodes = [];
                const noneOpt = document.createElement('option'); noneOpt.value = ''; noneOpt.textContent = t('app.khong_dung_ho_so_kenh'); qNodes.push(noneOpt);
                for (const p of presets) {
                    const opt = document.createElement('option'); opt.value = p.id; opt.textContent = p.name; qNodes.push(opt);
                }
                qSelect.replaceChildren(...qNodes);
                qSelect.value = channelPresetsStore.active_id || '';
                if (byId('queue-apply-preset-btn')) byId('queue-apply-preset-btn').disabled = !qSelect.value;
            }
            const sSelect = byId('setting-preset-select');
            if (sSelect) {
                const prev = sSelect.value;
                const sNodes = [];
                if (!presets.length) {
                    const opt = document.createElement('option'); opt.value = ''; opt.textContent = t('app.chua_co_ho_so_kenh'); sNodes.push(opt);
                } else {
                    for (const p of presets) {
                        const opt = document.createElement('option'); opt.value = p.id;
                        opt.textContent = `${p.name}${p.id === channelPresetsStore.active_id ? t('app.dang_dung') : ''}`;
                        sNodes.push(opt);
                    }
                }
                sSelect.replaceChildren(...sNodes);
                const chosen = presets.some(p => p.id === prev) ? prev : (channelPresetsStore.active_id || presets[0]?.id || '');
                sSelect.value = chosen;
                const activePreset = currentChannelPreset();
                if (preserveFormForId && activePreset && activePreset.id === preserveFormForId) {
                    const opts = activePreset.editor_options || {};
                    if (!presetEditorDraft || typeof presetEditorDraft !== 'object') {
                        presetEditorDraft = JSON.parse(JSON.stringify(opts));
                    } else {
                        presetEditorDraft.watermark_path = opts.watermark_path || '';
                        presetEditorDraft.watermark_enabled = Boolean(opts.watermark_enabled);
                    }
                    if (byId('setting-preset-watermark-status')) {
                        byId('setting-preset-watermark-status').textContent = opts.watermark_path
                            ? t('app.da_gan_logo_png_rieng') : t('app.chua_gan_logo_png_rieng');
                    }
                    const warnings = channelPresetsStore.resolved_warnings?.[activePreset.id] || [];
                    if (byId('setting-preset-warnings')) byId('setting-preset-warnings').textContent = warnings.join(' ');
                } else {
                    renderChannelPresetEditor(activePreset);
                }
            }
        }

        async function loadChannelPresets({withProfiles = false} = {}) {
            if (!byId('queue-channel-preset') && !byId('setting-preset-select')) return;
            const sequence = ++presetLoadSequence;
            try {
                const tasks = [fetchJson('/api/channel-presets')];
                if (withProfiles) {
                    tasks.push(fetchJson('/api/uploader/profiles').then(
                        data => ({ok: true, data}),
                        () => ({ok: false, data: null}),
                    ));
                }
                const [presetData, profileResult] = await Promise.all(tasks);
                if (sequence !== presetLoadSequence) return;
                if (withProfiles) {
                    if (profileResult?.ok && Array.isArray(profileResult.data?.profiles)) {
                        presetUploaderProfiles = profileResult.data.profiles;
                        presetUploaderProfilesLoaded = true;
                        presetUploaderProfilesFailed = false;
                    } else if (!presetUploaderProfilesLoaded) {
                        presetUploaderProfilesFailed = true;
                    }
                }
                renderChannelPresetsStore(presetData);
                if (byId('setting-preset-status')) byId('setting-preset-status').textContent = t('app.count_ho_so', {count: channelPresetsStore.presets.length});
            } catch (error) {
                if (sequence !== presetLoadSequence) return;
                if (byId('setting-preset-status')) byId('setting-preset-status').textContent = error.message;
            }
        }

        async function createChannelPreset() {
            await runOnce('channel-preset-crud', async () => {
                const presets = channelPresetsStore.presets || [];
                let idx = presets.length + 1;
                let name = t('app.ho_so_kenh_idx', {idx});
                while (presets.some(p => p.name === name)) { idx += 1; name = t('app.ho_so_kenh_idx', {idx}); }
                try {
                    const data = await fetchJson('/api/channel-presets', {
                        method: 'POST',
                        body: JSON.stringify({
                            name, description: '', glossary_id: glossaryStore.active_id || 'default',
                            editor_options: {reframe: 'vertical', mask_mode: 'boxblur', crop_box: null, subtitle_animation: 'word_pop', subtitle_highlight_color: '#ffd54a', subtitle_max_words_per_chunk: 4},
                            publish_defaults: {profile_ids: [], upload_mode: 'assisted', visibility: 'private', confirm_public_auto: false},
                            activate: true,
                        }),
                    });
                    presetLoadSequence += 1;
                    renderChannelPresetsStore(data);
                    if (byId('setting-preset-select') && data.preset?.id) {
                        byId('setting-preset-select').value = data.preset.id;
                        renderChannelPresetEditor(currentChannelPreset());
                    }
                    const nameInput = byId('setting-preset-name');
                    if (nameInput) { nameInput.focus(); nameInput.select?.(); }
                    showToast(t('app.da_tao_ho_so_kenh', {name}));
                } catch (error) { showToast(error.message, 'error'); }
            });
        }

        function sanitizePresetEditorOptions(rawOpts, fallbackOpts = {}) {
            const editorDefaults = window.VietSubEditor?.helpers?.defaults || {};
            const cleaned = {};
            for (const [key, value] of Object.entries(rawOpts || {})) {
                if (typeof value === 'number' && !Number.isFinite(value)) {
                    const fallback = fallbackOpts?.[key] ?? editorDefaults[key];
                    if (typeof fallback === 'number' && Number.isFinite(fallback)) cleaned[key] = fallback;
                    continue;
                }
                if (value === null && key !== 'crop_box') {
                    const fallback = fallbackOpts?.[key] ?? editorDefaults[key];
                    if (fallback !== undefined && fallback !== null) cleaned[key] = fallback;
                    continue;
                }
                cleaned[key] = typeof value === 'object' && value !== null ? JSON.parse(JSON.stringify(value)) : value;
            }
            return cleaned;
        }

        function captureCurrentEditorOptionsIntoPreset() {
            const preset = currentChannelPreset();
            if (!preset) {
                showToast(t('app.hay_tao_hoac_chon_mot'), 'error');
                return;
            }
            const editorState = window.VietSubEditor?.state?.();
            if (!editorState?.options) {
                showToast(t('app.hay_mo_mot_du_an'), 'error');
                return;
            }
            const fallbackOpts = presetEditorDraft || preset.editor_options || {};
            const captured = sanitizePresetEditorOptions(editorState.options, fallbackOpts);
            captured.crop_box = null;
            // Watermark paths are project-scoped; keep the preset's own watermark asset if any.
            const existingWm = presetEditorDraft?.watermark_path || '';
            captured.watermark_path = existingWm;
            if (!existingWm) captured.watermark_enabled = false;
            presetEditorDraft = captured;
            if (byId('setting-preset-reframe')) byId('setting-preset-reframe').value = captured.reframe || 'original';
            if (byId('setting-preset-mask-mode')) byId('setting-preset-mask-mode').value = captured.mask_mode || 'boxblur';
            if (byId('setting-preset-sub-anim')) byId('setting-preset-sub-anim').value = captured.subtitle_animation || 'static';
            if (byId('setting-preset-sub-highlight')) byId('setting-preset-sub-highlight').value = captured.subtitle_highlight_color || '#ffd54a';
            if (byId('setting-preset-sub-max-words')) byId('setting-preset-sub-max-words').value = String(captured.subtitle_max_words_per_chunk || 4);
            if (byId('setting-preset-banner')) byId('setting-preset-banner').value = captured.banner_text || '';
            showToast(t('app.da_nap_cau_hinh_auto'));
        }

        async function saveCurrentChannelPreset() {
            await runOnce('channel-preset-crud', async () => {
                const preset = currentChannelPreset();
                if (!preset) return;
                const name = (byId('setting-preset-name')?.value || '').trim();
                if (!name) { showToast(t('app.ten_ho_so_kenh_khong'), 'error'); return; }
                const description = (byId('setting-preset-desc')?.value || '').trim();
                const glossary_id = presetGlossaryTouched
                    ? (byId('setting-preset-glossary')?.value || 'default')
                    : (glossariesLoaded ? (byId('setting-preset-glossary')?.value || preset.glossary_id || 'default') : (preset.glossary_id || 'default'));
                const baseOpts = sanitizePresetEditorOptions(presetEditorDraft || preset.editor_options || {}, preset.editor_options || {});
                baseOpts.reframe = byId('setting-preset-reframe')?.value || 'original';
                baseOpts.mask_mode = byId('setting-preset-mask-mode')?.value || 'boxblur';
                baseOpts.crop_box = null;
                baseOpts.subtitle_animation = byId('setting-preset-sub-anim')?.value || 'static';
                baseOpts.subtitle_highlight_color = byId('setting-preset-sub-highlight')?.value || '#ffd54a';
                const parsedMaxWords = Number(byId('setting-preset-sub-max-words')?.value);
                baseOpts.subtitle_max_words_per_chunk = Number.isInteger(parsedMaxWords) && parsedMaxWords >= 2 && parsedMaxWords <= 8 ? parsedMaxWords : 4;
                baseOpts.banner_text = (byId('setting-preset-banner')?.value || '').trim();
                let selectedProfiles;
                if (!presetUploaderProfilesLoaded) {
                    selectedProfiles = Array.isArray(preset.publish_defaults?.profile_ids)
                        ? [...preset.publish_defaults.profile_ids] : [];
                } else {
                    const container = byId('setting-preset-profiles');
                    selectedProfiles = [];
                    for (const label of (container?.children || [])) {
                        const cb = label.querySelector?.('input[type="checkbox"]') || label.children?.[0];
                        if (cb?.checked && cb.value) selectedProfiles.push(cb.value);
                    }
                }
                const upload_mode = byId('setting-preset-upload-mode')?.value || 'assisted';
                const visibility = byId('setting-preset-visibility')?.value || 'private';
                const confirm_public_auto = byId('setting-preset-confirm-public-auto')?.checked === true;
                try {
                    const data = await fetchJson(`/api/channel-presets/${encodeURIComponent(preset.id)}`, {
                        method: 'PUT',
                        body: JSON.stringify({
                            name, description, glossary_id, editor_options: baseOpts,
                            publish_defaults: {profile_ids: selectedProfiles, upload_mode, visibility, confirm_public_auto},
                        }),
                    });
                    presetLoadSequence += 1;
                    renderChannelPresetsStore(data);
                    if (byId('setting-preset-status')) byId('setting-preset-status').textContent = t('app.da_luu_ho_so');
                    showToast(t('app.da_luu_ho_so_kenh', {name}));
                } catch (error) {
                    if (byId('setting-preset-status')) byId('setting-preset-status').textContent = error.message;
                    showToast(error.message, 'error');
                }
            });
        }

        async function uploadChannelPresetWatermark() {
            const preset = currentChannelPreset();
            const input = byId('setting-preset-watermark-file');
            const file = input?.files?.[0];
            if (!preset || !file) return;
            await runOnce('channel-preset-crud', async () => {
                try {
                    const body = new FormData();
                    body.append('image', file);
                    const data = await fetchJson(`/api/channel-presets/${encodeURIComponent(preset.id)}/watermark`, {method: 'POST', body, timeoutMs: 60000});
                    presetLoadSequence += 1;
                    renderChannelPresetsStore(data, {preserveFormForId: preset.id});
                    showToast(t('app.da_luu_logo_png_cho', {name: preset.name}));
                } catch (error) {
                    showToast(error.message, 'error');
                } finally {
                    input.value = '';
                }
            });
        }

        async function deleteCurrentChannelPreset() {
            const preset = currentChannelPreset();
            if (!preset || !window.confirm(t('app.xoa_ho_so_kenh_name', {name: preset.name}))) return;
            await runOnce('channel-preset-crud', async () => {
                try {
                    const data = await fetchJson(`/api/channel-presets/${encodeURIComponent(preset.id)}`, {method: 'DELETE'});
                    presetLoadSequence += 1;
                    renderChannelPresetsStore(data);
                    showToast(t('app.da_xoa_ho_so_kenh', {name: preset.name}));
                } catch (error) { showToast(error.message, 'error'); }
            });
        }

        async function applyChannelPreset(presetId) {
            if (!presetId) return;
            const sequence = ++applyPresetSequence;
            const targetJobId = workspaceProjects.editor || '';
            const previousPreset = (channelPresetsStore.presets || []).find(item => item.id === presetId) || null;
            try {
                const payload = {activate: true};
                if (targetJobId) payload.job_id = targetJobId;
                const data = await fetchJson(`/api/channel-presets/${encodeURIComponent(presetId)}/apply`, {
                    method: 'POST', body: JSON.stringify(payload),
                });
                if (sequence !== applyPresetSequence) return;
                if (data.glossary_store) {
                    glossaryLoadSequence += 1;
                    glossariesLoaded = true;
                    renderGlossaryStore(data.glossary_store);
                }
                if (data.presets_store) {
                    presetLoadSequence += 1;
                    renderChannelPresetsStore(data.presets_store);
                }
                const matchedPreset = (data.presets_store?.presets || channelPresetsStore.presets || []).find(item => item.id === presetId) || previousPreset;
                const presetCropBox = matchedPreset?.editor_options?.crop_box ?? null;
                const detail = {
                    ...data,
                    target_job_id: targetJobId,
                    apply_sequence: sequence,
                    preset_crop_box: presetCropBox,
                };
                document.dispatchEvent(new CustomEvent('vietsub:apply-channel-preset', {detail}));
                const warn = Array.isArray(data.warnings) && data.warnings.length ? ` (${data.warnings[0]})` : '';
                showToast(t('app.da_ap_dung_ho_so', {preset_name: data.preset_name, warn}));
            } catch (error) {
                if (sequence === applyPresetSequence) showToast(error.message, 'error');
            }
        }

        async function testTranslationApi() {
            const button = byId('test-api-btn');
            button.disabled = true;
            button.textContent = t('app.dang_kiem_tra');
            try {
                await saveSettingsNow({silent:true, throwOnError:true});
                const data = await fetchJson('/api/translation/test', {method:'POST', timeoutMs: 200000});
                showToast(t('app.provider_model_ket_noi_ok', {provider: data.provider, model: data.model}));
            } catch (error) {
                showToast(error.message, 'error');
            } finally {
                button.disabled = false;
                button.textContent = t('app.kiem_tra_ket_noi_api');
            }
        }

        async function clearTranslationApiKey() {
            if (!translationApiKeySet || !window.confirm(t('app.xoa_api_key_da_luu'))) return;
            await saveSettingsNow({clearApiKey:true});
        }

        async function chooseOutputDirectory() {
            if (!window.pywebview || !window.pywebview.api) {
                showToast(t('app.nut_chon_thu_muc_hoat'), 'error');
                return;
            }
            try {
                const selected = await window.pywebview.api.select_output_directory(byId('setting-output').value.trim());
                if (!selected) return;
                byId('setting-output').value = selected;
                clearTimeout(saveSettingsTimer);
                await saveSettingsNow();
            } catch (error) { showToast(error.message || String(error), 'error'); }
        }

        function paintVideocrPath(data) {
            const input = byId('setting-videocr-path'), help = byId('videocr-path-help');
            input.value = typeof data.videocr_path === 'string' ? data.videocr_path : '';
            const resolved = typeof data.videocr_resolved_path === 'string' ? data.videocr_resolved_path : '';
            help.dataset.state = data.videocr_found ? '' : 'error';
            help.textContent = data.videocr_found
                ? `${input.value ? t('app.dang_dung_2') : t('app.da_tu_tim_thay')}: ${resolved}`
                : t('app.chua_tim_thay_videocr_cli');
        }

        async function saveVideocrPath(value) {
            try {
                const data = await fetchJson('/api/settings', {method: 'POST', body: JSON.stringify({videocr_path: value})});
                paintVideocrPath(data); loadHealth();
                showToast(data.videocr_found ? t('app.da_cap_nhat_duong_dan') : t('app.chua_tim_thay_videocr'), data.videocr_found ? 'success' : 'error');
            } catch (error) { showToast(error.message || String(error), 'error'); }
        }

        async function chooseVideocrDirectory() {
            if (!window.pywebview || !window.pywebview.api) {
                showToast(t('app.nut_chon_thu_muc_hoat'), 'error');
                return;
            }
            try {
                const selected = await window.pywebview.api.select_videocr_directory(byId('setting-videocr-path').value.trim());
                if (selected) await saveVideocrPath(selected);
            } catch (error) { showToast(error.message || String(error), 'error'); }
        }

        async function loadHealth() {
            const list = byId('diagnostics-list'), checking = document.createElement('span');
            checking.textContent = t('app.dang_kiem_tra'); list.replaceChildren(checking);
            try {
                const data = await fetchJson('/api/health'); list.replaceChildren();
                healthReadiness = {local: Boolean(data.ready_local), douyin: Boolean(data.ready_douyin), sources: data.ready_sources || {}};
                renderQueue();
                const labels = {videocr:'VideOCR',ffprobe:'FFprobe',ffmpeg:'FFmpeg',translation:t('app.bo_may_dich'),notebook:'Gemini Notebook',browser:t('app.trinh_duyet_tu_dong_hoa'),douyin_source:t('app.tai_douyin_kuaishou'),ytdlp:'yt-dlp',js_runtime:t('app.javascript_cho_youtube')};
                // The browser check carries the name of the browser chosen in Settings.
                Object.entries(data.checks || {}).forEach(([key,item]) => { const row=document.createElement('div'); row.className=`diagnostic-item ${item.ok?'ok':item.required?'error':''}`; row.title=item.detail||''; const strong=document.createElement('strong'); strong.textContent=`${item.label||labels[key]||key}: ${item.ok?'OK':item.required?t('app.thieu'):t('app.tuy_chon')}`; const small=document.createElement('small'); small.textContent=item.detail||''; row.append(strong,small); list.appendChild(row); });
            } catch (error) { healthReadiness = {local: false, douyin: false, sources: {}}; renderQueue(); list.textContent = error.message; }
        }

        function sessionState(site, browserConnected) {
            if (!browserConnected) return {text: t('app.browsername_chua_mo', {browserName}), css: ''};
            if (site.logged_in === true) return {text: t('app.da_dang_nhap'), css: 'ok'};
            if (site.logged_in === false) return {text: t('app.chua_dang_nhap'), css: 'warn'};
            return site.has_cookies ? {text: t('app.co_cookie_chua_ro_dang'), css: ''} : {text: t('app.chua_co_cookie'), css: 'warn'};
        }

        function renderSourceSessions(data) {
            const list = byId('source-sessions');
            list.replaceChildren();
            const sites = (data && data.sites) || {};
            const order = sourceSessionSites.length ? sourceSessionSites : Object.keys(sites).map(key => ({key, label: sites[key].label || key}));
            order.forEach(({key, label}) => {
                const site = sites[key] || {};
                const row = document.createElement('div'); row.className = 'source-session-row';
                const info = document.createElement('div');
                const name = document.createElement('strong'); name.textContent = label || key;
                const detail = document.createElement('small');
                detail.textContent = site.manual_cookie || sourceCookiesSet[key] ? t('app.dang_dung_cookie_thu_cong') : '';
                info.append(name, detail);
                const connected = Boolean(data && data.browser_connected);
                const state = sessionState(site, connected);
                const pill = document.createElement('span'); pill.className = `session-pill ${state.css}`; pill.textContent = state.text;
                const button = document.createElement('button'); button.type = 'button'; button.className = 'btn-ghost';
                button.textContent = t('app.mo_value_tren_browsername', {value: label || key, browserName});
                button.onclick = () => openSourceLogin(key, label || key);
                row.append(info, pill, button);
                list.appendChild(row);
            });
            byId('source-sessions-help').textContent = (data && data.error) || (data && data.browser_connected
                ? t('app.trang_thai_doc_tu_cookie', {browserName})
                : t('app.browsername_chua_mo_bam_mo', {browserName}));
        }

        async function loadSourceSessions() {
            try {
                renderSourceSessions(await fetchJson('/api/sources/sessions', {timeoutMs: 30000}));
            } catch (error) {
                byId('source-sessions-help').textContent = error.message;
            }
        }

        async function openSourceLogin(key, label) {
            await runOnce(`open-source-${key}`, async () => {
                try {
                    await fetchJson(`/api/sources/${encodeURIComponent(key)}/open`, {method: 'POST', timeoutMs: 90000});
                    showToast(t('app.da_mo_label_tren_browsername', {label, browserName}));
                    checkEdge();
                } catch (error) { showToast(error.message, 'error'); }
            });
        }

        function renderSourceCookieSites() {
            const select = byId('setting-source-cookie-site');
            const previous = select.value;
            select.replaceChildren();
            sourceSessionSites.forEach(({key, label}) => {
                const option = document.createElement('option'); option.value = key; option.textContent = label;
                select.appendChild(option);
            });
            if (previous && sourceSessionSites.some(site => site.key === previous)) select.value = previous;
            else if (sourceSessionSites.length) select.value = sourceSessionSites[0].key;
            updateSourceCookieHelp();
        }

        function updateSourceCookieHelp() {
            const key = byId('setting-source-cookie-site').value;
            const label = (sourceSessionSites.find(site => site.key === key) || {}).label || key || t('app.nen_tang');
            const saved = Boolean(sourceCookiesSet[key]);
            byId('clear-source-cookie-btn').disabled = !saved;
            byId('setting-source-cookie').placeholder = saved
                ? t('app.da_luu_cookie_label_dan', {label})
                : t('app.dan_cookie_header_cua_label', {label});
        }

        async function saveSourceCookie(clear = false) {
            const key = byId('setting-source-cookie-site').value;
            if (!key) return;
            const value = clear ? null : byId('setting-source-cookie').value.trim();
            if (!clear && !value) { showToast(t('app.hay_dan_chuoi_cookie_truoc'), 'error'); return; }
            if (clear && !window.confirm(t('app.xoa_cookie_thu_cong_da'))) return;
            try {
                const saved = await fetchJson('/api/settings', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({source_cookies: {[key]: value}})});
                sourceCookiesSet = saved.source_cookies_set || sourceCookiesSet;
                byId('setting-source-cookie').value = '';
                updateSourceCookieHelp();
                showToast(clear ? t('app.da_xoa_cookie_thu_cong') : t('app.da_luu_cookie_ma_hoa'));
                loadSourceSessions();
            } catch (error) { showToast(error.message, 'error'); }
        }

        async function saveCookiesFile(path) {
            try {
                const saved = await fetchJson('/api/settings', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({cookies_file: path})});
                byId('setting-cookies-file').value = saved.cookies_file ?? path;
                showToast(path ? t('app.yt_dlp_se_dung_file') : t('app.da_bo_file_cookies_txt'));
            } catch (error) { showToast(error.message, 'error'); }
        }

        async function chooseCookiesFile() {
            const api = window.pywebview && window.pywebview.api;
            if (!api || typeof api.choose_cookies_file !== 'function') {
                showToast(t('app.nut_chon_file_hoat_dong'), 'error');
                return;
            }
            try {
                const selected = await api.choose_cookies_file();
                if (selected) await saveCookiesFile(selected);
            } catch (error) { showToast(error.message || String(error), 'error'); }
        }

        async function loadHistory() {
            const field = byId('history-field');
            const list = byId('history-list');
            try {
                const data = await fetchJson('/api/history'); list.replaceChildren();
                // Only shown to people who used Douzy before v1.6.0.
                field.hidden = !data.length;
                if (!data.length) return;
                data.slice(0,8).forEach(item => { const row=document.createElement('div'); row.className='history-row'; const info=document.createElement('div'); const title=document.createElement('strong'); title.textContent=item.title||`Douyin ${item.aweme_id}`; const meta=document.createElement('small'); meta.textContent=`ID ${item.aweme_id}`; info.append(title,meta); const button=document.createElement('button'); button.className='btn-ghost'; button.textContent=t('app.nap'); button.onclick=()=>{invalidatePreview(); byId('url-input').value=`https://www.douyin.com/video/${item.aweme_id}`; byId('project-name').value=item.title||''; autoProjectName=item.title||''; byId('char-count').textContent=t('app.count_ky_tu', {count: byId('url-input').value.length}); updateNamePreview(); if (window.VietSubWorkbench) window.VietSubWorkbench.focusSource(); else window.scrollTo({top:0,behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});}; row.append(info,button); list.appendChild(row); });
            } catch (_) { field.hidden = true; }
        }

        function ensureSelectOption(select, value, label = value) {
            if (!select || value === undefined || value === null) return;
            const target = String(value);
            const existing = [...(select.options || []), ...(select.children || [])];
            if (existing.some(opt => opt && opt.value === target)) return;
            const option = document.createElement('option');
            option.value = target;
            option.textContent = label || target;
            select.appendChild(option);
        }

        function syncDatalist(id, values) {
            const list = byId(id);
            if (!list || !Array.isArray(values) || !values.length) return;
            const nodes = values.filter(v => typeof v === 'string' && v.trim()).map(v => {
                const opt = document.createElement('option');
                opt.value = v;
                return opt;
            });
            if (nodes.length) list.replaceChildren(...nodes);
        }

        function effectiveTtsProviders() {
            const tts = audioSettingsState.tts || {};
            const base = capabilityTtsProviders.length
                ? capabilityTtsProviders
                : (Array.isArray(tts.providers) ? tts.providers : []);
            return base.map(item => {
                const name = item.name;
                const state = name === 'elevenlabs' ? tts.elevenlabs : name === 'azure_speech' ? tts.azure_speech : null;
                const configured = typeof item.configured === 'boolean'
                    ? (state ? Boolean(state.api_key_set) : item.configured)
                    : (item.requires_key ? Boolean(state?.api_key_set) : true);
                return {...item, configured};
            });
        }

        function providerDisplayLabel(name) {
            const found = effectiveTtsProviders().find(item => item.name === name);
            if (found?.label) return found.label;
            return name === 'elevenlabs' ? 'ElevenLabs' : name === 'azure_speech' ? 'Azure AI Speech' : name;
        }

        function renderTtsProviderSummary() {
            const providers = effectiveTtsProviders();
            const summary = byId('setting-tts-providers-summary');
            const tts = audioSettingsState.tts || {};
            if (summary) {
                const chips = providers.map(item => {
                    const chip = document.createElement('span');
                    let cls = 'audio-provider-chip';
                    let text = item.label || item.name;
                    if (item.official) {
                        const missingRegion = item.name === 'azure_speech' && item.configured && !(tts.azure_speech?.region || '').trim();
                        cls += item.configured && !missingRegion ? ' ok' : ' warn';
                        const detail = missingRegion
                            ? t('app.thieu_region_azure')
                            : item.configured ? t('app.da_co_key') : t('app.thieu_key');
                        text = `${t('app.provider_chinh_thuc', {label: item.label || item.name})} (${detail})`;
                    } else {
                        text = t('app.provider_tuy_chon', {label: item.label || item.name});
                    }
                    chip.className = cls;
                    chip.textContent = text;
                    return chip;
                });
                summary.replaceChildren(...chips);
            }
            const select = byId('setting-tts-provider');
            if (select) {
                const official = providers.filter(item => item.official);
                if (official.length) {
                    const previous = select.value || 'elevenlabs';
                    const nodes = official.map(item => {
                        const opt = document.createElement('option');
                        opt.value = item.name;
                        opt.textContent = item.label || item.name;
                        return opt;
                    });
                    select.replaceChildren(...nodes);
                    select.value = official.some(item => item.name === previous) ? previous : official[0].name;
                }
            }
        }

        function updateTtsKeyUI(prefix, keySet) {
            const pill = byId(`${prefix}-key-status`);
            const editBtn = byId(`${prefix}-key-edit-btn`);
            const clearBtn = byId(`${prefix}-key-clear-btn`);
            const help = byId(`${prefix}-key-help`);
            const input = byId(`setting-${prefix}-api-key`);
            if (pill) {
                pill.textContent = keySet ? t('app.da_cau_hinh') : t('app.chua_cau_hinh');
                pill.className = `session-pill ${keySet ? 'ok' : 'warn'}`;
            }
            if (editBtn) editBtn.textContent = keySet ? t('app.cap_nhat_api_key') : t('app.nhap_api_key_moi');
            if (clearBtn) clearBtn.disabled = !keySet;
            if (help) help.textContent = keySet ? t('app.tts_key_da_cau_hinh_mo_ta') : t('app.tts_key_chua_cau_hinh_mo_ta');
            if (input) input.value = '';
        }

        function updateOfficialTtsProviderUI() {
            const select = byId('setting-tts-provider');
            const selected = select?.value || 'elevenlabs';
            const elPanel = byId('elevenlabs-tts-settings');
            const azPanel = byId('azure-tts-settings');
            if (elPanel) elPanel.hidden = selected !== 'elevenlabs';
            if (azPanel) azPanel.hidden = selected !== 'azure_speech';
            const tts = audioSettingsState.tts || {};
            const elSet = Boolean(tts.elevenlabs?.api_key_set);
            const azSet = Boolean(tts.azure_speech?.api_key_set);
            const azRegion = String(tts.azure_speech?.region || '').trim();
            updateTtsKeyUI('elevenlabs', elSet);
            updateTtsKeyUI('azure', azSet);
            const headerPill = byId('setting-tts-provider-status');
            if (headerPill) {
                if (selected === 'azure_speech') {
                    const ready = azSet && Boolean(azRegion);
                    headerPill.textContent = ready ? t('app.da_cau_hinh') : (azSet ? t('app.thieu_region_azure') : t('app.chua_cau_hinh'));
                    headerPill.className = `session-pill ${ready ? 'ok' : 'warn'}`;
                } else {
                    headerPill.textContent = elSet ? t('app.da_cau_hinh') : t('app.chua_cau_hinh');
                    headerPill.className = `session-pill ${elSet ? 'ok' : 'warn'}`;
                }
            }
        }

        function toggleTtsKeyEditor(provider, open) {
            const prefix = provider === 'azure_speech' ? 'azure' : 'elevenlabs';
            const editor = byId(`${prefix}-key-editor`);
            const input = byId(`setting-${prefix}-api-key`);
            if (input) input.value = '';
            if (editor) editor.hidden = !open;
            if (open && input) input.focus();
        }

        function applyAudioSettingsView(data) {
            if (!data || typeof data !== 'object') return;
            if (data.asr && typeof data.asr === 'object') {
                audioSettingsState.asr = {...audioSettingsState.asr, ...data.asr};
            }
            if (data.tts && typeof data.tts === 'object') {
                audioSettingsState.tts = {
                    ...audioSettingsState.tts,
                    ...data.tts,
                    elevenlabs: {...audioSettingsState.tts.elevenlabs, ...(data.tts.elevenlabs || {})},
                    azure_speech: {...audioSettingsState.tts.azure_speech, ...(data.tts.azure_speech || {})},
                    providers: Array.isArray(data.tts.providers) ? data.tts.providers : audioSettingsState.tts.providers,
                };
            }
            const asr = audioSettingsState.asr;
            const el = audioSettingsState.tts.elevenlabs;
            const az = audioSettingsState.tts.azure_speech;
            if (byId('setting-subtitle-source')) byId('setting-subtitle-source').value = asr.subtitle_source || 'ocr';
            if (byId('setting-asr-model')) byId('setting-asr-model').value = asr.asr_model || 'small';
            syncDatalist('setting-asr-model-list', asr.models);
            if (byId('setting-asr-language')) {
                if (asr.asr_language) ensureSelectOption(byId('setting-asr-language'), asr.asr_language);
                byId('setting-asr-language').value = asr.asr_language || '';
            }
            if (byId('setting-asr-device')) byId('setting-asr-device').value = asr.asr_device || 'auto';
            if (byId('setting-asr-compute-type')) byId('setting-asr-compute-type').value = asr.asr_compute_type || 'auto';
            if (byId('setting-asr-vad-filter')) byId('setting-asr-vad-filter').checked = asr.asr_vad_filter !== false;
            if (byId('setting-asr-local-only')) byId('setting-asr-local-only').checked = asr.asr_local_files_only === true;
            if (byId('setting-asr-install-cmd') && asr.install_command) byId('setting-asr-install-cmd').value = asr.install_command;

            if (byId('setting-elevenlabs-model')) byId('setting-elevenlabs-model').value = el.model || 'eleven_flash_v2_5';
            syncDatalist('setting-elevenlabs-model-list', el.models);
            if (byId('setting-elevenlabs-voice-id')) byId('setting-elevenlabs-voice-id').value = el.voice_id || '';
            if (byId('setting-elevenlabs-language')) {
                if (el.language) ensureSelectOption(byId('setting-elevenlabs-language'), el.language);
                byId('setting-elevenlabs-language').value = el.language ?? 'vi';
            }
            if (byId('setting-elevenlabs-workers')) {
                byId('setting-elevenlabs-workers').value = String(el.workers || 2);
                if (el.max_workers) byId('setting-elevenlabs-workers').max = String(el.max_workers);
            }
            if (byId('setting-azure-region')) byId('setting-azure-region').value = az.region || '';
            if (byId('setting-azure-voice')) {
                if (az.voice) ensureSelectOption(byId('setting-azure-voice'), az.voice);
                byId('setting-azure-voice').value = az.voice || '';
            }
            if (byId('setting-azure-workers')) {
                byId('setting-azure-workers').value = String(az.workers || 4);
                if (az.max_workers) byId('setting-azure-workers').max = String(az.max_workers);
            }
            renderTtsProviderSummary();
            updateOfficialTtsProviderUI();
        }

        async function loadAudioSettings({withCapabilities = false} = {}) {
            const sequence = ++audioSettingsSequence;
            try {
                const data = await fetchJson('/api/audio/settings');
                if (sequence !== audioSettingsSequence) return;
                if (data && (data.asr || data.tts)) applyAudioSettingsView(data);
            } catch (_) { /* Non-fatal during boot or mocked unit tests. */ }
            if (withCapabilities && !capabilityTtsProviders.length) {
                try {
                    const caps = await fetchJson('/api/editor/capabilities');
                    if (Array.isArray(caps?.tts_providers)) {
                        capabilityTtsProviders = caps.tts_providers;
                        renderTtsProviderSummary();
                        updateOfficialTtsProviderUI();
                    }
                } catch (_) { /* Non-fatal if editor capabilities are unavailable. */ }
            }
        }

        async function saveAudioSettings(patch, options = {}) {
            try {
                const saved = await fetchJson('/api/audio/settings', {
                    method: 'POST',
                    body: JSON.stringify(patch),
                });
                if (saved && (saved.asr || saved.tts)) applyAudioSettingsView(saved);
                document.dispatchEvent(new CustomEvent('vietsub:audio-settings-updated', {detail: saved}));
                if (patch && Object.hasOwn(patch, 'subtitle_source')) loadHealth();
                if (!options.silent) showToast(options.toastMessage || t('app.da_luu_cau_hinh_am_thanh'));
                return saved;
            } catch (error) {
                applyAudioSettingsView(audioSettingsState);
                showToast(error.message, 'error');
                return null;
            }
        }

        async function saveTtsApiKey(provider) {
            const prefix = provider === 'azure_speech' ? 'azure' : 'elevenlabs';
            const input = byId(`setting-${prefix}-api-key`);
            const value = (input?.value || '').trim();
            if (!value) {
                showToast(t('app.hay_nhap_api_key_truoc'), 'error');
                input?.focus();
                return;
            }
            const field = provider === 'azure_speech' ? 'azure_speech_api_key' : 'elevenlabs_api_key';
            const label = providerDisplayLabel(provider);
            const saved = await saveAudioSettings({[field]: value}, {toastMessage: t('app.da_luu_api_key_provider', {provider: label})});
            if (saved) toggleTtsKeyEditor(provider, false);
        }

        async function clearTtsApiKey(provider) {
            const state = provider === 'azure_speech' ? audioSettingsState.tts.azure_speech : audioSettingsState.tts.elevenlabs;
            if (!state?.api_key_set) return;
            const label = providerDisplayLabel(provider);
            if (!window.confirm(t('app.xoa_api_key_provider', {provider: label}))) return;
            const field = provider === 'azure_speech' ? 'azure_speech_api_key' : 'elevenlabs_api_key';
            const saved = await saveAudioSettings({[field]: null}, {toastMessage: t('app.da_xoa_api_key_provider', {provider: label})});
            if (saved) toggleTtsKeyEditor(provider, false);
        }

        async function loadOfficialTtsVoices(provider) {
            const isAzure = provider === 'azure_speech';
            const button = byId(isAzure ? 'azure-load-voices-btn' : 'elevenlabs-load-voices-btn');
            const help = byId(isAzure ? 'azure-voice-help' : 'elevenlabs-voice-help');
            const label = providerDisplayLabel(provider);
            if (button) button.disabled = true;
            if (help) help.textContent = t('app.dang_nap_giong_provider', {provider: label});
            try {
                const lang = isAzure ? 'vi' : (byId('setting-elevenlabs-language')?.value || 'vi');
                const data = await fetchJson(`/api/editor/voices?provider=${encodeURIComponent(provider)}&language=${encodeURIComponent(lang)}`, {timeoutMs: 30000});
                const voices = Array.isArray(data?.voices) ? data.voices.filter(v => v && typeof v.id === 'string' && v.id) : [];
                if (isAzure) {
                    const select = byId('setting-azure-voice');
                    if (select) {
                        const currentVal = select.value || audioSettingsState.tts.azure_speech?.voice || '';
                        const nodes = [];
                        const emptyOpt = document.createElement('option');
                        emptyOpt.value = '';
                        emptyOpt.textContent = t('settings.chua_chon_giong_mac_dinh');
                        nodes.push(emptyOpt);
                        for (const voice of voices) {
                            const opt = document.createElement('option');
                            opt.value = voice.id;
                            opt.textContent = voice.name ? `${voice.name} (${voice.id})` : voice.id;
                            nodes.push(opt);
                        }
                        select.replaceChildren(...nodes);
                        if (currentVal) ensureSelectOption(select, currentVal);
                        select.value = currentVal;
                    }
                } else {
                    const select = byId('setting-elevenlabs-voice-select');
                    if (select) {
                        const currentVal = byId('setting-elevenlabs-voice-id')?.value.trim() || '';
                        const nodes = [];
                        const promptOpt = document.createElement('option');
                        promptOpt.value = '';
                        promptOpt.textContent = t('app.chon_giong_da_nap');
                        nodes.push(promptOpt);
                        for (const voice of voices) {
                            const opt = document.createElement('option');
                            opt.value = voice.id;
                            opt.textContent = voice.name ? `${voice.name} (${voice.id})` : voice.id;
                            nodes.push(opt);
                        }
                        select.replaceChildren(...nodes);
                        select.hidden = !voices.length;
                        if (voices.some(v => v.id === currentVal)) select.value = currentVal;
                    }
                }
                if (help) help.textContent = t('app.da_nap_count_giong_provider', {count: voices.length, provider: label});
            } catch (error) {
                if (help) help.textContent = error.message;
                showToast(error.message, 'error');
            } finally {
                if (button) button.disabled = false;
            }
        }

        async function loadAsrStatus() {
            const sequence = ++asrStatusSequence;
            const pill = byId('setting-asr-status-pill');
            const detail = byId('setting-asr-status-detail');
            const button = byId('check-asr-status-btn');
            if (pill) {
                pill.textContent = t('app.dang_kiem_tra');
                pill.className = 'session-pill';
            }
            if (button) button.disabled = true;
            try {
                const data = await fetchJson('/api/asr/status', {timeoutMs: 35000});
                if (sequence !== asrStatusSequence) return;
                const ready = data?.available === true;
                if (pill) {
                    pill.textContent = ready ? t('app.san_sang') : t('app.asr_chua_cai_dat');
                    pill.className = `session-pill ${ready ? 'ok' : 'warn'}`;
                }
                if (detail && typeof data?.reason === 'string') detail.textContent = data.reason;
                if (byId('setting-asr-install-cmd') && typeof data?.install_command === 'string' && data.install_command) {
                    byId('setting-asr-install-cmd').value = data.install_command;
                }
                if (data?.settings && typeof data.settings === 'object') applyAudioSettingsView({asr: data.settings});
            } catch (error) {
                if (sequence !== asrStatusSequence) return;
                if (pill) {
                    pill.textContent = t('app.asr_loi_kiem_tra');
                    pill.className = 'session-pill warn';
                }
                if (detail) detail.textContent = error.message;
            } finally {
                if (sequence === asrStatusSequence && button) button.disabled = false;
            }
        }

        async function copyAsrInstallCommand() {
            const input = byId('setting-asr-install-cmd');
            if (!input?.value) return;
            try {
                if (typeof navigator === 'undefined' || !navigator.clipboard?.writeText) throw new Error('clipboard');
                await navigator.clipboard.writeText(input.value);
                showToast(t('app.da_sao_chep_lenh_asr'));
            } catch (_) {
                input.focus();
                input.select();
                showToast(t('app.khong_sao_chep_duoc_lenh'), 'error');
            }
        }

        function paintMcpBridge(data) {
            const toggle = byId('setting-mcp-bridge-enabled');
            const badge = byId('mcp-bridge-status-badge');
            const portInput = byId('setting-mcp-bridge-port');
            const meta = byId('mcp-bridge-meta');
            const copyHttp = byId('mcp-copy-http-btn');
            const copyStdio = byId('mcp-copy-stdio-btn');
            const rotateBtn = byId('mcp-rotate-token-btn');
            if (!toggle || !badge || !meta) return;
            const running = data?.running === true;
            const enabled = data?.enabled === true;
            const port = Number(data?.port) || 8765;
            const tools = Number(data?.tool_count) || 22;
            toggle.checked = enabled;
            if (portInput && document.activeElement !== portInput) portInput.value = String(port);
            if (running) {
                badge.dataset.state = 'on';
                badge.textContent = t('app.mcp_dang_chay');
                meta.textContent = t('app.mcp_meta_dang_chay', {url: data.url || `http://127.0.0.1:${port}/mcp`, tools, preview: data.token_preview || '••••'});
            } else if (data?.last_error) {
                badge.dataset.state = 'error';
                badge.textContent = t('app.mcp_loi_trang_thai');
                meta.textContent = data.last_error;
            } else {
                badge.dataset.state = 'off';
                badge.textContent = t('settings.mcp_dang_tat');
                meta.textContent = t('app.mcp_meta_da_tat', {tools, port});
            }
            if (copyHttp) copyHttp.disabled = !running;
            if (copyStdio) copyStdio.disabled = !running;
            if (rotateBtn) rotateBtn.disabled = !enabled;
        }

        async function loadMcpBridgeStatus() {
            if (!byId('mcp-bridge-settings')) return;
            try {
                const data = await fetchJson('/api/mcp/bridge');
                paintMcpBridge(data);
            } catch (_) {}
        }

        async function saveMcpBridge(payload, toastMessage) {
            const toggle = byId('setting-mcp-bridge-enabled');
            try {
                const data = await fetchJson('/api/mcp/bridge', {
                    method: 'POST',
                    body: JSON.stringify(payload),
                });
                paintMcpBridge(data);
                if (toastMessage) showToast(toastMessage);
            } catch (error) {
                showToast(error.message || String(error), 'error');
                if (toggle) await loadMcpBridgeStatus();
            }
        }

        async function applyMcpBridgePort() {
            const portInput = byId('setting-mcp-bridge-port');
            const parsed = Number(portInput?.value);
            if (!Number.isInteger(parsed) || parsed < 1024 || parsed > 65535) {
                showToast(t('app.mcp_cong_khong_hop_le'), 'error');
                return;
            }
            await saveMcpBridge({port: parsed}, t('app.mcp_da_doi_cong', {port: parsed}));
        }

        async function copyMcpBridgeSnippet(kind) {
            try {
                const data = await fetchJson('/api/mcp/bridge/config-snippet', {method: 'POST', body: JSON.stringify({})});
                const text = kind === 'stdio' ? data.stdio_json : data.http_json;
                if (!text || typeof navigator === 'undefined' || !navigator.clipboard?.writeText) throw new Error('clipboard');
                await navigator.clipboard.writeText(text);
                showToast(kind === 'stdio' ? t('app.mcp_da_sao_chep_stdio') : t('app.mcp_da_sao_chep_http'));
            } catch (error) {
                const message = error?.message === 'clipboard' ? t('app.mcp_khong_sao_chep_duoc') : (error?.message || t('app.mcp_khong_sao_chep_duoc'));
                showToast(message, 'error');
            }
        }

        function bootApp() {
            // data-app-ready marks the end of the first loads. Automation waits for it: the page keeps the
            // /api/events stream open, so the network never goes idle.
            Promise.allSettled([loadSettings(), loadAudioSettings(), loadMcpBridgeStatus(), loadHealth(), loadHistory(), loadQueue(), checkEdge(), checkForUpdate(), loadSourceSessions(), loadChannelPresets()])
                .then(() => { if (document.documentElement) document.documentElement.dataset.appReady = '1'; });
            scheduleQueuePolling(); startEventStream(); setInterval(checkEdge, 5000);
            byId('queue-page-prev').onclick = () => showQueuePage(queuePage - 1);
            byId('queue-page-next').onclick = () => showQueuePage(queuePage + 1);
            wireQueueFilter();
        }

        window.addEventListener('load', () => {
            window.VietSubWorkbench?.init({request: fetchJson, notify: showToast, endCropDrag, updateSteps, refreshProject,
                projectReceived: (workspace, snapshot) => {
                    if (Object.hasOwn(workspaceProjects, workspace)) workspaceProjects[workspace] = snapshot?.job_id || '';
                }});
            byId('preview-form').addEventListener('submit', preparePreview);
            byId('local-video-btn').onclick=chooseLocalVideo;
            byId('local-video-input').setAttribute('accept', 'video/mp4,video/x-matroska,.mp4,.mkv');
            byId('local-video-input').addEventListener('change', prepareLocalPreview);
            byId('batch-queue-btn').onclick = importShareLinks;
            byId('local-batch-btn').onclick = () => byId('local-batch-input').click();
            byId('local-batch-input').addEventListener('change', async () => {
                const input = byId('local-batch-input');
                try { await importLocalFiles(Array.from(input.files || [])); }
                finally { input.value = ''; }
            });
            const dropZone = byId('local-drop-zone');
            dropZone.addEventListener('dragover', event => { event.preventDefault(); if (!batchImportBusy && !localPreviewBusy && !linkPreviewBusy) dropZone.classList.add('is-dragover'); });
            dropZone.addEventListener('dragleave', event => { if (!dropZone.contains(event.relatedTarget)) dropZone.classList.remove('is-dragover'); });
            dropZone.addEventListener('drop', dropLocalFiles);
            byId('url-input').addEventListener('input', () => {
                setUrlError();
                invalidatePreview();
                refreshComposerControls();
            });
            byId('queue-select-all').addEventListener('change', event => setQueueSelection(event.target.checked ? 'all' : 'none'));
            byId('queue-select-success').onclick = () => setQueueSelection('success');
            byId('queue-select-finished').onclick = () => setQueueSelection('finished');
            byId('queue-select-old').onclick = () => setQueueSelection('old');
            byId('queue-clear-selection').onclick = () => setQueueSelection('none');
            byId('bulk-delete-btn').onclick = openBulkDelete;
            byId('bulk-delete-cancel').onclick = closeBulkDelete;
            byId('bulk-delete-confirm').onclick = deleteSelectedQueueJobs;
            for (const id of ['bulk-delete-records', 'bulk-delete-files', 'bulk-keep-srt']) byId(id).addEventListener('change', () => refreshBulkEstimate());
            byId('bulk-estimate-retry').onclick = () => refreshBulkEstimate(true);
            byId('bulk-delete-dialog').addEventListener('cancel', event => { event.preventDefault(); closeBulkDelete(); });
            for (const id of ['setting-auto-delete-source-video', 'setting-generate-publish-metadata']) byId(id).addEventListener('change', saveSettings);
            byId('project-name').addEventListener('input', () => { autoProjectName = ''; updateNamePreview(); });
            byId('add-queue-btn').addEventListener('click', addToQueue);
            byId('preview-player').addEventListener('loadedmetadata', () => {
                const player = byId('preview-player');
                if (!currentPreview || player.dataset.previewId !== currentPreview.id || !player.videoWidth || !player.videoHeight) return;
                currentPreview.video_resolution = {width: player.videoWidth, height: player.videoHeight};
                const stage = byId('video-stage'); stage.style.aspectRatio = `${player.videoWidth} / ${player.videoHeight}`; stage.style.minHeight = '0';
                byId('preview-status').value = currentPreview.source_type === 'local' ? t('app.video_local_san_sang') : t('app.san_sang_chinh_crop');
                refreshComposerControls();
            });
            byId('preview-player').addEventListener('error', () => {
                const player = byId('preview-player');
                if (!currentPreview || player.dataset.previewId !== currentPreview.id) return;
                if (currentPreview.video_resolution) {
                    // H.265 or some MKV files do not play in WebView2, but FFprobe already read the size.
                    byId('preview-status').value = t('app.khong_phat_duoc_trong_app');
                    refreshComposerControls();
                    return;
                }
                byId('preview-status').value = t('app.khong_doc_duoc_metadata_video');
                byId('add-queue-btn').disabled = true;
            });
            byId('crop-box').addEventListener('pointerdown', startCropDrag);
            window.addEventListener('pointermove', moveCrop); window.addEventListener('pointerup', endCropDrag);
            window.addEventListener('pointercancel', endCropDrag); byId('crop-box').addEventListener('lostpointercapture', endCropDrag);
            ['crop-x','crop-y','crop-width','crop-height'].forEach(id => byId(id).addEventListener('change', cropFromInputs));
            byId('full-frame-btn').onclick=()=>setCrop({crop_x:0,crop_y:0,crop_width:1,crop_height:1});
            byId('lower-third-btn').onclick=()=>setCrop({crop_x:.04,crop_y:.64,crop_width:.92,crop_height:.30});
            byId('save-crop-btn').onclick=saveDefaultCrop;
            byId('start-queue-btn').onclick=startQueue; byId('cancel-btn').onclick=cancelJob; byId('clear-finished-btn').onclick=clearFinished;
            byId('open-result-btn').onclick=openResult;
            for (const name of ['editor', 'uploader']) byId(`result-${name}-btn`).onclick = () => handoffProject(resultJobId, name);
            byId('setting-translation-provider').addEventListener('change', () => { updateTranslationProviderUI(true); saveSettings(); });
            byId('setting-translation-instructions').addEventListener('change', saveSettings);
            byId('reset-translation-instructions-btn').onclick=resetTranslationInstructions;
            byId('apply-translation-preset-btn').onclick=applyTranslationPreset;
            if (byId('setting-glossary-select')) {
                byId('settings-open-btn')?.addEventListener('click', () => {
                    loadGlossaries();
                    loadChannelPresets({withProfiles: true});
                    loadAudioSettings({withCapabilities: true});
                    loadAsrStatus();
                });
                byId('setting-glossary-select').addEventListener('change', event => activateGlossary(event.target.value));
                byId('setting-glossary-new-btn').onclick = createGlossaryProfile;
                byId('setting-glossary-export-btn').onclick = () => runOnce('glossary-crud', exportGlossaries);
                byId('setting-glossary-import-btn').onclick = () => byId('setting-glossary-import-file').click();
                byId('setting-glossary-import-file').addEventListener('change', event => {
                    const file = event.target.files && event.target.files[0];
                    event.target.value = '';            // so the same file can be chosen again
                    runOnce('glossary-crud', () => importGlossariesFromFile(file));
                });
                byId('setting-glossary-delete-btn').onclick = deleteCurrentGlossary;
                byId('setting-glossary-save-btn').onclick = saveCurrentGlossary;
                byId('setting-glossary-add-entry-btn').onclick = () => {
                    const list = byId('setting-glossary-entries');
                    const row = createGlossaryEntryRow();
                    list.appendChild(row);
                    row.querySelector?.('input[data-glossary-field="source"]')?.focus();
                };
                byId('setting-glossary-entries').addEventListener('click', event => {
                    const btn = event.target?.closest?.('[data-glossary-remove]') || (event.target?.dataset?.glossaryRemove ? event.target : null);
                    if (btn) btn.parentElement?.remove?.();
                });
            }
            if (byId('queue-channel-preset')) {
                byId('queue-channel-preset').addEventListener('change', async event => {
                    const id = event.target.value || '';
                    if (byId('queue-apply-preset-btn')) byId('queue-apply-preset-btn').disabled = !id;
                    await runOnce('channel-preset-active', async () => {
                        try {
                            const data = await fetchJson('/api/channel-presets/active', {method: 'POST', body: JSON.stringify({active_id: id})});
                            presetLoadSequence += 1;
                            renderChannelPresetsStore(data);
                            if (data.glossary_store) {
                                glossaryLoadSequence += 1;
                                glossariesLoaded = true;
                                renderGlossaryStore(data.glossary_store);
                                const presetObj = (channelPresetsStore.presets || []).find(p => p.id === id);
                                const activeGloss = (glossaryStore.profiles || []).find(g => g.id === glossaryStore.active_id);
                                if (presetObj) showToast(t('app.ho_so_kenh_name_tu', {name: presetObj.name, value: activeGloss?.name || glossaryStore.active_id}));
                            }
                        } catch (error) { showToast(error.message, 'error'); }
                    });
                });
                byId('queue-apply-preset-btn').onclick = () => applyChannelPreset(byId('queue-channel-preset').value);
                byId('queue-auto-edit').addEventListener('change', () => {
                    const on = byId('queue-auto-edit').checked;
                    if (byId('queue-auto-publish')) {
                        byId('queue-auto-publish').disabled = !on;
                        if (!on) byId('queue-auto-publish').checked = false;
                    }
                    saveSettingsNow({silent: true});
                });
                byId('queue-auto-publish').addEventListener('change', () => saveSettingsNow({silent: true}));
            }
            if (byId('setting-preset-select')) {
                byId('setting-preset-select').addEventListener('change', () => renderChannelPresetEditor(currentChannelPreset()));
                byId('setting-preset-glossary')?.addEventListener('change', event => {
                    presetGlossaryDesired = event.target.value || 'default';
                    presetGlossaryTouched = true;
                });
                byId('setting-preset-new-btn').onclick = createChannelPreset;
                byId('setting-preset-apply-btn').onclick = () => applyChannelPreset(byId('setting-preset-select').value);
                byId('setting-preset-delete-btn').onclick = deleteCurrentChannelPreset;
                byId('setting-preset-save-btn').onclick = saveCurrentChannelPreset;
                byId('setting-preset-capture-btn').onclick = captureCurrentEditorOptionsIntoPreset;
                byId('setting-preset-watermark-file').addEventListener('change', uploadChannelPresetWatermark);
                byId('setting-preset-upload-mode').addEventListener('change', updatePresetPublicConfirmVisibility);
                byId('setting-preset-visibility').addEventListener('change', updatePresetPublicConfirmVisibility);
                document.addEventListener('vietsub:glossaries-updated', () => {
                    const desired = presetGlossaryTouched
                        ? (byId('setting-preset-glossary')?.value || presetGlossaryDesired || 'default')
                        : (currentChannelPreset()?.glossary_id || presetGlossaryDesired || 'default');
                    syncPresetGlossaryDropdown(desired);
                });
            }
            byId('setting-notebook').addEventListener('change', saveSettings); byId('setting-output').addEventListener('change', saveSettings); byId('ocr-lang').addEventListener('change', saveSettings);
            byId('setting-api-base-url').addEventListener('change', saveSettings); byId('setting-api-model').addEventListener('change', saveSettings); byId('setting-api-key').addEventListener('change', saveSettings);
            byId('test-api-btn').onclick=testTranslationApi; byId('clear-api-key-btn').onclick=clearTranslationApiKey;
            byId('setting-ocr-speed').addEventListener('change', saveSettings); byId('setting-frames-skip').addEventListener('change', saveSettings);
            byId('choose-output-btn').onclick=chooseOutputDirectory;
            byId('choose-videocr-btn').onclick=chooseVideocrDirectory;
            byId('detect-videocr-btn').onclick=()=>saveVideocrPath('');
            byId('setting-edge-background').addEventListener('change', saveSettings); byId('show-edge-btn').onclick=showEdgeLogin;
            byId('setting-browser-kind').addEventListener('change', () => {
                updateBrowserSettingsUI();
                if (byId('setting-browser-kind').value === 'custom' && !byId('setting-browser-path').value.trim()) {
                    byId('browser-help').textContent = t('app.chon_hoac_dan_duong_dan');
                    return;
                }
                saveSettings();
            });
            byId('setting-browser-path').addEventListener('change', saveSettings);
            byId('choose-browser-path-btn').onclick=chooseBrowserExecutable;
            byId('create-shortcut-btn').onclick=createDesktopShortcut;
            byId('export-diagnostics-btn').onclick=()=>runOnce('export-diagnostics', exportDiagnostics);
            byId('setting-check-updates').addEventListener('change', saveSettings);
            byId('setting-update-prereleases').addEventListener('change', async () => {
                const prereleasesEnabled = byId('setting-update-prereleases').checked === true;
                try {
                    await saveSettingsNow({throwOnError: true});
                } catch (_) {
                    return;
                }
                if (byId('setting-check-updates').checked) checkForUpdate(true);
                else if (!prereleasesEnabled) hideStaleBetaBanner();
            });
            byId('setting-ui-language').addEventListener('change', event => switchLanguage(event.target.value));
            byId('check-update-btn').onclick=()=>runOnce('check-update', () => checkForUpdate(true));
            byId('health-btn').onclick=loadHealth;
            byId('refresh-sessions-btn').onclick=loadSourceSessions;
            byId('setting-source-cookie-site').addEventListener('change', updateSourceCookieHelp);
            byId('save-source-cookie-btn').onclick=()=>saveSourceCookie(false);
            byId('clear-source-cookie-btn').onclick=()=>saveSourceCookie(true);
            byId('choose-cookies-file-btn').onclick=chooseCookiesFile;
            byId('setting-cookies-file').addEventListener('change', () => saveCookiesFile(byId('setting-cookies-file').value.trim()));
            byId('setting-subtitle-source')?.addEventListener('change', () => saveAudioSettings({subtitle_source: byId('setting-subtitle-source').value}));
            byId('setting-asr-model')?.addEventListener('change', () => saveAudioSettings({asr_model: byId('setting-asr-model').value.trim()}));
            byId('setting-asr-language')?.addEventListener('change', () => saveAudioSettings({asr_language: byId('setting-asr-language').value}));
            byId('setting-asr-device')?.addEventListener('change', () => saveAudioSettings({asr_device: byId('setting-asr-device').value}));
            byId('setting-asr-compute-type')?.addEventListener('change', () => saveAudioSettings({asr_compute_type: byId('setting-asr-compute-type').value}));
            byId('setting-asr-vad-filter')?.addEventListener('change', () => saveAudioSettings({asr_vad_filter: byId('setting-asr-vad-filter').checked === true}));
            byId('setting-asr-local-only')?.addEventListener('change', () => saveAudioSettings({asr_local_files_only: byId('setting-asr-local-only').checked === true}));
            if (byId('check-asr-status-btn')) byId('check-asr-status-btn').onclick = () => runOnce('asr-status', loadAsrStatus);
            if (byId('copy-asr-install-btn')) byId('copy-asr-install-btn').onclick = copyAsrInstallCommand;
            if (byId('setting-mcp-bridge-enabled')) {
                byId('setting-mcp-bridge-enabled').addEventListener('change', () => {
                    const enabled = byId('setting-mcp-bridge-enabled').checked === true;
                    const portVal = Number(byId('setting-mcp-bridge-port')?.value);
                    const payload = Number.isInteger(portVal) && portVal >= 1024 && portVal <= 65535
                        ? {enabled, port: portVal}
                        : {enabled};
                    runOnce('mcp-bridge-toggle', () => saveMcpBridge(payload, enabled ? t('app.mcp_da_bat') : t('app.mcp_da_tat')));
                });
            }
            if (byId('mcp-apply-port-btn')) byId('mcp-apply-port-btn').onclick = () => runOnce('mcp-bridge-port', applyMcpBridgePort);
            if (byId('mcp-copy-http-btn')) byId('mcp-copy-http-btn').onclick = () => runOnce('mcp-copy-http', () => copyMcpBridgeSnippet('http'));
            if (byId('mcp-copy-stdio-btn')) byId('mcp-copy-stdio-btn').onclick = () => runOnce('mcp-copy-stdio', () => copyMcpBridgeSnippet('stdio'));
            if (byId('mcp-rotate-token-btn')) byId('mcp-rotate-token-btn').onclick = () => runOnce('mcp-rotate-token', () => saveMcpBridge({rotate_token: true}, t('app.mcp_da_tao_token_moi')));
            byId('setting-tts-provider')?.addEventListener('change', updateOfficialTtsProviderUI);
            if (byId('elevenlabs-key-edit-btn')) byId('elevenlabs-key-edit-btn').onclick = () => toggleTtsKeyEditor('elevenlabs', true);
            if (byId('elevenlabs-key-cancel-btn')) byId('elevenlabs-key-cancel-btn').onclick = () => toggleTtsKeyEditor('elevenlabs', false);
            if (byId('elevenlabs-key-save-btn')) byId('elevenlabs-key-save-btn').onclick = () => runOnce('tts-key-elevenlabs', () => saveTtsApiKey('elevenlabs'));
            if (byId('elevenlabs-key-clear-btn')) byId('elevenlabs-key-clear-btn').onclick = () => runOnce('tts-key-elevenlabs', () => clearTtsApiKey('elevenlabs'));
            byId('setting-elevenlabs-model')?.addEventListener('change', () => saveAudioSettings({elevenlabs_model: byId('setting-elevenlabs-model').value.trim()}));
            byId('setting-elevenlabs-voice-id')?.addEventListener('change', () => saveAudioSettings({elevenlabs_voice_id: byId('setting-elevenlabs-voice-id').value.trim()}));
            byId('setting-elevenlabs-voice-select')?.addEventListener('change', () => {
                const chosen = byId('setting-elevenlabs-voice-select').value;
                if (!chosen) return;
                byId('setting-elevenlabs-voice-id').value = chosen;
                saveAudioSettings({elevenlabs_voice_id: chosen});
            });
            byId('setting-elevenlabs-language')?.addEventListener('change', () => saveAudioSettings({elevenlabs_language: byId('setting-elevenlabs-language').value}));
            byId('setting-elevenlabs-workers')?.addEventListener('change', () => {
                const value = Number(byId('setting-elevenlabs-workers').value);
                if (Number.isInteger(value)) saveAudioSettings({elevenlabs_workers: value});
                else applyAudioSettingsView(audioSettingsState);
            });
            if (byId('elevenlabs-load-voices-btn')) byId('elevenlabs-load-voices-btn').onclick = () => runOnce('tts-voices-elevenlabs', () => loadOfficialTtsVoices('elevenlabs'));
            if (byId('azure-key-edit-btn')) byId('azure-key-edit-btn').onclick = () => toggleTtsKeyEditor('azure_speech', true);
            if (byId('azure-key-cancel-btn')) byId('azure-key-cancel-btn').onclick = () => toggleTtsKeyEditor('azure_speech', false);
            if (byId('azure-key-save-btn')) byId('azure-key-save-btn').onclick = () => runOnce('tts-key-azure', () => saveTtsApiKey('azure_speech'));
            if (byId('azure-key-clear-btn')) byId('azure-key-clear-btn').onclick = () => runOnce('tts-key-azure', () => clearTtsApiKey('azure_speech'));
            byId('setting-azure-region')?.addEventListener('change', () => saveAudioSettings({azure_speech_region: byId('setting-azure-region').value.trim()}));
            byId('setting-azure-voice')?.addEventListener('change', () => saveAudioSettings({azure_speech_voice: byId('setting-azure-voice').value}));
            byId('setting-azure-workers')?.addEventListener('change', () => {
                const value = Number(byId('setting-azure-workers').value);
                if (Number.isInteger(value)) saveAudioSettings({azure_speech_workers: value});
                else applyAudioSettingsView(audioSettingsState);
            });
            if (byId('azure-load-voices-btn')) byId('azure-load-voices-btn').onclick = () => runOnce('tts-voices-azure', () => loadOfficialTtsVoices('azure_speech'));
            document.addEventListener('vietsub:editor-capabilities-updated', event => {
                const providers = event?.detail?.tts_providers;
                if (Array.isArray(providers)) {
                    capabilityTtsProviders = providers;
                    renderTtsProviderSummary();
                    updateOfficialTtsProviderUI();
                }
            });
            byId('update-btn').onclick=installUpdate;
            updateNamePreview(); bootApp();
        });
