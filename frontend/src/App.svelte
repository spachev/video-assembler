<script>
  import { onMount, onDestroy } from 'svelte';

  let videos = [];
  let musicThemes = [];
  let productions = [];
  let config = { default_font: 'Sans', default_font_size: 60, output_filename: 'assembled_output.mp4', production_dir: '' };

  let saveTimer = null;
  let lastSavedPayload = '';
  let stateRestored = false;

  let draggedIndex = null;
  let dragOverIndex = null;


  let loading = true;

  // Map of filename -> settings object (persists while switching videos)
  let videoState = {};
  let selectedName = null;

  let videoEl;
  let currentTime = 0;
  let duration = 0;
  let manualTimeInput = '0.000';

  // Zoom window for the timeline slider
  let zoomWindow = 0; // 0 = full video
  let viewStart = 0;
  let viewEnd = 0;

  let previewRotation = false;

  let assembling = false;
  let statusMsg = '';
  let errorMsg = '';

  let previewOutputName = '';
  let outputPreviewUrl = '';
  let selectedProduction = '';

  const fonts = ['Sans', 'Serif', 'Monospace', 'Arial', 'DejaVu Sans', 'Liberation Sans', 'Courier New', 'Georgia'];
  const rotations = [
    { value: 0, label: '0° (None)' },
    { value: 90, label: '90° Clockwise' },
    { value: 180, label: '180°' },
    { value: 270, label: '270° (90° Counter-CW)' }
  ];
  const positions = [
    { value: 'bottom-center', label: 'Bottom Center' },
    { value: 'bottom-left', label: 'Bottom Left' },
    { value: 'bottom-right', label: 'Bottom Right' },
    { value: 'top-center', label: 'Top Center' },
    { value: 'top-left', label: 'Top Left' },
    { value: 'top-right', label: 'Top Right' },
    { value: 'center', label: 'Center' }
  ];

  function buildTimestampedFilename(baseName) {
    const now = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    const stamp = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}_${pad(now.getHours())}-${pad(now.getMinutes())}-${pad(now.getSeconds())}`;
    const name = baseName || 'assembled_output.mp4';
    const dot = name.lastIndexOf('.');
    if (dot > 0) {
      return `${name.slice(0, dot)}_${stamp}${name.slice(dot)}`;
    }
    return `${name}_${stamp}.mp4`;
  }

  async function loadProductions() {
    try {
      const res = await fetch('/api/productions');
      if (res.ok) {
        productions = await res.json();
      }
    } catch (e) {
      console.error('Failed to load productions:', e);
    }
  }

  function selectProduction(filename) {
    selectedProduction = filename;
    if (!filename) {
      outputPreviewUrl = '';
      return;
    }
    const found = productions.find((p) => p.filename === filename);
    outputPreviewUrl = found ? found.url : `/api/media/production/${encodeURIComponent(filename)}`;
  }

    function handleDragStart(event, index) {
    draggedIndex = index;
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', String(index));
  }

  function handleDragOver(event, index) {
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
    if (dragOverIndex !== index) {
      dragOverIndex = index;
    }
  }

  function handleDrop(event, targetIndex) {
    event.preventDefault();
    if (draggedIndex === null || draggedIndex === targetIndex) {
      draggedIndex = null;
      dragOverIndex = null;
      return;
    }

    const updated = [...videos];
    const [moved] = updated.splice(draggedIndex, 1);
    updated.splice(targetIndex, 0, moved);
    videos = updated;

    draggedIndex = null;
    dragOverIndex = null;
  }

  function handleDragEnd() {
    draggedIndex = null;
    dragOverIndex = null;
  }


  function buildUiStatePayload() {
    return {
      selectedName,
      videoOrder: videos.map((v) => v.filename),
      videoState,
      selectedProduction,
      previewOutputName,
      currentTime,
      zoomWindow
    };
  }

  async function persistStateIfChanged() {
    if (loading || !stateRestored) return;
    const payload = buildUiStatePayload();
    const serialized = JSON.stringify(payload);
    if (serialized === lastSavedPayload) return;

    try {
      const res = await fetch('/api/state', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: serialized
      });
      if (res.ok) {
        lastSavedPayload = serialized;
      }
    } catch (e) {
      // Backend may be restarting; retry on the next 1-second tick
    }
  }

  onMount(async () => {
    try {
      const [cfgRes, vidRes, musRes, stateRes] = await Promise.all([
        fetch('/api/config'),
        fetch('/api/videos'),
        fetch('/api/music'),
        fetch('/api/state')
      ]);
      if (cfgRes.ok) {
        config = await cfgRes.json();
        previewOutputName = buildTimestampedFilename(config.output_filename);
      }
      if (musRes.ok) musicThemes = await musRes.json();

      const saved = stateRes.ok ? await stateRes.json() : {};
      const savedVideoState = saved && typeof saved.videoState === 'object' ? saved.videoState : {};

      if (vidRes.ok) {
        videos = await vidRes.json();
        if (Array.isArray(saved.videoOrder) && saved.videoOrder.length > 0) {
          const orderMap = new Map(saved.videoOrder.map((name, i) => [name, i]));
          videos = [...videos].sort((a, b) => {
            const ia = orderMap.has(a.filename) ? orderMap.get(a.filename) : Number.MAX_SAFE_INTEGER;
            const ib = orderMap.has(b.filename) ? orderMap.get(b.filename) : Number.MAX_SAFE_INTEGER;
            return ia - ib;
          });
        }

        const nextState = {};
        for (const v of videos) {
          const defaults = {
            include: false,
            start: 0,
            end: v.duration > 0 ? Number(v.duration.toFixed(3)) : 0,
            text: '',
            position: 'top-center',
            font: config.default_font || 'Sans',
            font_size: config.default_font_size || 60,
            rotation: 0,
            music_theme: '',
            music_volume: 0.3,
            disable_original_audio: false
          };
          nextState[v.filename] = savedVideoState[v.filename]
            ? { ...defaults, ...savedVideoState[v.filename] }
            : defaults;
        }
        videoState = nextState;

        if (saved.selectedName && nextState[saved.selectedName]) {
          selectedName = saved.selectedName;
          currentTime = typeof saved.currentTime === 'number'
            ? saved.currentTime
            : (nextState[saved.selectedName].start ?? 0);
          manualTimeInput = currentTime.toFixed(3);
          zoomWindow = typeof saved.zoomWindow === 'number' ? saved.zoomWindow : 0;
        } else if (videos.length > 0) {
          selectVideo(videos[0].filename);
        }
      }

      if (saved.previewOutputName) {
        previewOutputName = saved.previewOutputName;
      }

      await loadProductions();
      if (saved.selectedProduction) {
        selectProduction(saved.selectedProduction);
      }

      lastSavedPayload = JSON.stringify(buildUiStatePayload());
      stateRestored = true;
      saveTimer = setInterval(persistStateIfChanged, 1000);
    } catch (e) {
      errorMsg = `Failed to load initial data: ${e.message}`;
    } finally {
      loading = false;
    }
  });

  onDestroy(() => {
    if (saveTimer) {
      clearInterval(saveTimer);
      saveTimer = null;
    }
  });

  $: selectedVideo = videos.find((v) => v.filename === selectedName) || null;
  $: activeState = selectedName ? videoState[selectedName] : null;
  $: includedCount = videos.filter((v) => videoState[v.filename]?.include).length;

  function selectVideo(filename) {
    if (selectedName && selectedName !== filename && videoState[selectedName] && videoState[filename]) {
      const prev = videoState[selectedName];
      videoState[filename] = {
        ...videoState[filename],
        font: prev.font,
        font_size: prev.font_size,
        music_theme: prev.music_theme,
        disable_original_audio: prev.disable_original_audio,
        position: prev.position
      };
      videoState = videoState;
    }

    selectedName = filename;
    previewRotation = false;
    currentTime = videoState[filename]?.start ?? 0;
    manualTimeInput = currentTime.toFixed(3);
    zoomWindow = 0;
    if (videoEl) {
      videoEl.load();
    }
  }

  function handleLoadedMetadata() {
    duration = videoEl.duration || 0;
    if (activeState && activeState.end === 0 && duration > 0) {
      videoState[selectedName].end = Number(duration.toFixed(3));
      videoState = videoState;
    }
    updateZoomBounds();
    if (activeState) {
      videoEl.currentTime = activeState.start;
    }
  }

  function handleTimeUpdate() {
    if (!videoEl) return;
    currentTime = videoEl.currentTime;
    manualTimeInput = currentTime.toFixed(3);
    if (zoomWindow > 0 && (currentTime < viewStart || currentTime > viewEnd)) {
      updateZoomBounds();
    }
  }

  function updateZoomBounds() {
    if (zoomWindow <= 0 || zoomWindow >= duration) {
      viewStart = 0;
      viewEnd = duration || 1;
    } else {
      let half = zoomWindow / 2;
      viewStart = Math.max(0, currentTime - half);
      viewEnd = Math.min(duration, viewStart + zoomWindow);
      if (viewEnd - viewStart < zoomWindow) {
        viewStart = Math.max(0, viewEnd - zoomWindow);
      }
    }
  }

  function zoomIn() {
    if (!duration) return;
    const currentSpan = zoomWindow > 0 ? zoomWindow : duration;
    zoomWindow = Math.max(1, currentSpan / 2);
    updateZoomBounds();
  }

  function zoomOut() {
    if (!duration) return;
    if (zoomWindow === 0) return;
    const next = zoomWindow * 2;
    zoomWindow = next >= duration ? 0 : next;
    updateZoomBounds();
  }

  function resetZoom() {
    zoomWindow = 0;
    updateZoomBounds();
  }

  function onSliderInput(e) {
    const t = parseFloat(e.target.value);
    currentTime = t;
    manualTimeInput = t.toFixed(3);
    if (videoEl) videoEl.currentTime = t;
  }

  function applyManualTime() {
    const t = parseFloat(manualTimeInput);
    if (!Number.isNaN(t) && videoEl) {
      const clamped = Math.max(0, Math.min(duration || t, t));
      currentTime = clamped;
      videoEl.currentTime = clamped;
      updateZoomBounds();
    }
  }

  function markStart() {
    if (!activeState) return;
    videoState[selectedName].start = Number(currentTime.toFixed(3));
    if (videoState[selectedName].end < videoState[selectedName].start) {
      videoState[selectedName].end = duration ? Number(duration.toFixed(3)) : videoState[selectedName].start;
    }
    videoState = videoState;
  }

  function markEnd() {
    if (!activeState) return;
    videoState[selectedName].end = Number(currentTime.toFixed(3));
    if (videoState[selectedName].start > videoState[selectedName].end) {
      videoState[selectedName].start = 0;
    }
    videoState = videoState;
  }

  async function assemble() {
    errorMsg = '';
    statusMsg = '';

    const clips = videos
      .filter((v) => videoState[v.filename]?.include)
      .map((v) => {
        const s = videoState[v.filename];
        return {
          filename: v.filename,
          start: Number(s.start),
          end: Number(s.end),
          text: s.text,
          position: s.position,
          font: s.font,
          font_size: Number(s.font_size),
          rotation: Number(s.rotation),
          music_theme: s.music_theme || null,
          music_volume: Number(s.music_volume),
          disable_original_audio: Boolean(s.disable_original_audio)
        };
      });

    if (clips.length === 0) {
      errorMsg = 'Select at least one video to assemble.';
      return;
    }

    const outputName = buildTimestampedFilename(config.output_filename);
    previewOutputName = outputName;

    assembling = true;
    statusMsg = `Assembling ${clips.length} video(s) into ${outputName}...`;
    try {
      const res = await fetch('/api/assemble', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ clips, output_filename: outputName })
      });
      const data = await res.json();
      if (!res.ok) {
        errorMsg = data.detail || 'Assembly failed';
        statusMsg = '';
      } else {
        statusMsg = `Done! Output saved to: ${data.output_path}`;
        await loadProductions();
        selectProduction(outputName);
      }
    } catch (e) {
      errorMsg = e.message;
      statusMsg = '';
    } finally {
      assembling = false;
    }
  }
</script>

<div class="layout">
  <aside class="sidebar">
    <h2>Videos ({videos.length})</h2>
    <div class="video-list">
      {#if loading}
        <p class="muted">Loading...</p>
      {:else if videos.length === 0}
        <p class="muted">No videos found in <code>video_dir</code>.</p>
      {:else}

                {#each videos as v, idx (v.filename)}
          <!-- svelte-ignore a11y-no-static-element-interactions -->
          <div
            class="video-item"
            class:active={v.filename === selectedName}
            class:dragging={draggedIndex === idx}
            class:drag-over={dragOverIndex === idx && draggedIndex !== idx}
            draggable="true"
            on:dragstart={(e) => handleDragStart(e, idx)}
            on:dragover={(e) => handleDragOver(e, idx)}
            on:drop={(e) => handleDrop(e, idx)}
            on:dragend={handleDragEnd}
          >
            <span class="drag-handle" title="Drag to reorder">⋮⋮</span>
            <button class="video-btn" on:click={() => selectVideo(v.filename)}>
              <div class="vname">{v.filename}</div>
              <div class="vmeta">
                {v.timestamp} · {videoState[v.filename].start.toFixed(2)}s → {videoState[v.filename].end.toFixed(2)}s
              </div>
            </button>
            <input
              type="checkbox"
              bind:checked={videoState[v.filename].include}
              title="Include in final video"
            />
          </div>
        {/each}
      {/if}
    </div>

    <div class="assemble-box">
      <div class="output-info">
        Next output: <code>{previewOutputName || config.output_filename}</code>
      </div>
      <button class="primary full" on:click={assemble} disabled={assembling || includedCount === 0}>
        {assembling ? 'Assembling...' : `Assemble (${includedCount})`}
      </button>
      {#if statusMsg}<div class="msg ok">{statusMsg}</div>{/if}
      {#if errorMsg}<div class="msg err">{errorMsg}</div>{/if}
    </div>
  </aside>

  <main class="workspace">
    {#if loading}
      <p class="muted">Loading...</p>
    {:else if selectedVideo && activeState}
      <div class="player-wrap" class:previewing-rotation={previewRotation}>
        <!-- svelte-ignore a11y-media-has-caption -->
        <video
          bind:this={videoEl}
          src={selectedVideo.url}
          controls
          style={previewRotation ? `transform: rotate(${activeState.rotation}deg);` : ''}
          on:loadedmetadata={handleLoadedMetadata}
          on:timeupdate={handleTimeUpdate}
        ></video>
      </div>

      {#if previewRotation}
        <button
          class="exit-preview-btn"
          on:click={() => (previewRotation = false)}
        >
          Exit Preview
        </button>
      {/if}

      <div class="timeline-controls">
        <div class="row">
          <input
            class="slider"
            type="range"
            min={viewStart}
            max={viewEnd || 1}
            step={zoomWindow > 0 && zoomWindow <= 10 ? 0.01 : 0.05}
            value={currentTime}
            on:input={onSliderInput}
          />
        </div>
        <div class="row space-between">
          <div class="group">
            <label>Position (s):
              <input
                type="number"
                step="0.01"
                bind:value={manualTimeInput}
                on:keydown={(e) => e.key === 'Enter' && applyManualTime()}
                style="width: 100px"
              />
            </label>
            <button on:click={applyManualTime}>Go</button>
          </div>

          <div class="group">
            <button on:click={zoomIn}>Zoom In</button>
            <button on:click={zoomOut}>Zoom Out</button>
            <button on:click={resetZoom}>Reset Zoom</button>
            <span class="muted">
              Window: {viewStart.toFixed(2)}s – {viewEnd.toFixed(2)}s
            </span>
          </div>

          <div class="group">
            <button on:click={markStart}>Mark Start ({activeState.start.toFixed(2)}s)</button>
            <button on:click={markEnd}>Mark End ({activeState.end.toFixed(2)}s)</button>
          </div>
        </div>
      </div>

      <div class="settings-grid">
        <section class="card">
          <h3>Text Overlay &amp; Rotation</h3>
          <label class="field">
            Overlay Text (bottom / chosen position)
            <textarea rows="2" bind:value={activeState.text} placeholder="Enter text for this video..."></textarea>
          </label>
          <div class="row">
            <label class="field flex1">
              Position
              <select bind:value={activeState.position}>
                {#each positions as p}
                  <option value={p.value}>{p.label}</option>
                {/each}
              </select>
            </label>
            <label class="field flex1">
              Font
              <select bind:value={activeState.font}>
                {#each fonts as f}
                  <option value={f}>{f}</option>
                {/each}
              </select>
            </label>
            <label class="field" style="width: 90px;">
              Font Size
              <input type="number" min="10" max="200" bind:value={activeState.font_size} />
            </label>
            <label class="field" style="width: 220px;">
              Rotation
              <div class="row" style="flex-wrap: nowrap;">
                <select bind:value={activeState.rotation} style="flex: 1; min-width: 0;">
                  {#each rotations as r}
                    <option value={r.value}>{r.label}</option>
                  {/each}
                </select>
                <button
                  type="button"
                  on:click={() => (previewRotation = true)}
                  disabled={activeState.rotation === 0}
                  title="Preview rotated video"
                >
                  Preview
                </button>
              </div>
            </label>
          </div>
        </section>

        <section class="card">
          <h3>Music Theme</h3>
          <label class="field">
            Theme File
            <select bind:value={activeState.music_theme}>
              <option value="">-- None (Original Audio Only) --</option>
              {#each musicThemes as m}
                <option value={m}>{m}</option>
              {/each}
            </select>
          </label>
          <label class="checkbox-field">
            <input type="checkbox" bind:checked={activeState.disable_original_audio} />
            Disable original soundtrack (use music theme only)
          </label>
          <label class="field">
            Music Volume: {Math.round(activeState.music_volume * 100)}%
            <input
              type="range"
              min="0"
              max="1.5"
              step="0.05"
              bind:value={activeState.music_volume}
            />
          </label>
        </section>
      </div>

      <section class="card">
        <div class="row space-between">
          <h3>Assembled Output Preview ({productions.length})</h3>
          <button on:click={loadProductions}>Refresh List</button>
        </div>
        {#if productions.length === 0}
          <p class="muted">No assembled videos in <code>production_dir</code> yet.</p>
        {:else}
          <label class="field">
            Select Assembly to View
            <select value={selectedProduction} on:change={(e) => selectProduction(e.target.value)}>
              <option value="">-- Choose an assembly --</option>
              {#each productions as p (p.filename)}
                <option value={p.filename}>
                  {p.filename} ({p.modified} · {(p.size_bytes / 1048576).toFixed(1)} MB)
                </option>
              {/each}
            </select>
          </label>
          {#if outputPreviewUrl}
            <!-- svelte-ignore a11y-media-has-caption -->
            <video class="output-video" src={outputPreviewUrl} controls></video>
          {/if}
        {/if}
      </section>
    {:else}
      <p class="muted">No videos found in <code>video_dir</code>.</p>
    {/if}
  </main>
</div>

<style>
  .drag-handle {
    cursor: grab;
    color: var(--muted);
    font-size: 14px;
    line-height: 1;
    user-select: none;
    padding: 2px 3px;
  }
  .drag-handle:active {
    cursor: grabbing;
  }
  .video-item.dragging {
    opacity: 0.45;
  }
  .video-item.drag-over {
    border-top: 2px solid var(--accent);
  }

  .layout {
    display: grid;
    grid-template-columns: 340px 1fr;
    height: 100vh;
  }
  .sidebar {
    background: var(--panel);
    border-right: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    padding: 12px;
    overflow: hidden;
  }
  .sidebar h2 { margin: 4px 0 10px; font-size: 16px; }
  .video-list {
    flex: 1;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .video-item {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 6px;
    border-radius: 6px;
    border: 1px solid transparent;
  }
  .video-item.active {
    background: #232c3d;
    border-color: var(--accent);
  }
  .video-btn {
    flex: 1;
    text-align: left;
    background: transparent;
    border: none;
    padding: 2px;
    min-width: 0;
  }
  .vname {
    font-size: 13px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .vmeta { font-size: 11px; color: var(--muted); }
  .assemble-box {
    border-top: 1px solid var(--border);
    padding-top: 10px;
    margin-top: 10px;
  }
  .output-info { font-size: 12px; color: var(--muted); margin-bottom: 6px; word-break: break-all; }
  .full { width: 100%; padding: 10px; }
  .msg { font-size: 12px; margin-top: 8px; word-break: break-word; }
  .msg.ok { color: var(--ok); }
  .msg.err { color: var(--danger); }

  .workspace {
    padding: 16px;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  .player-wrap video,
  .output-video {
    width: 100%;
    max-height: 55vh;
    background: #000;
    border-radius: 8px;
  }
  .player-wrap.previewing-rotation {
    position: relative;
    z-index: 1000;
  }
  .exit-preview-btn {
    position: fixed;
    top: 16px;
    right: 16px;
    z-index: 9999;
    background: var(--danger);
    border-color: var(--danger);
    color: #fff;
    font-weight: 600;
    padding: 10px 18px;
    box-shadow: 0 4px 16px rgba(0, 0, 0, 0.55);
  }
  .exit-preview-btn:hover {
    filter: brightness(1.1);
  }
  .timeline-controls {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .slider { width: 100%; padding: 0; }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .space-between { justify-content: space-between; }
  .group { display: flex; gap: 6px; align-items: center; }
  .muted { color: var(--muted); font-size: 12px; }

  .settings-grid {
    display: grid;
    grid-template-columns: 1.5fr 1fr;
    gap: 12px;
  }
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .card h3 { margin: 0; font-size: 14px; }
  .field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
  .checkbox-field { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--text); }
  .flex1 { flex: 1; }
</style>
