import React from 'react';
import Plot from './plot/Plot';
import { useMonitorField } from './monitorSession';
import { t as $t } from './i18n';
import {
  advanceScopeRead, DEFAULT_SCOPE_SETTINGS, scopeTimebases, waveformSampleRate, WAVEFORM_CAPACITY,
} from './waveformScope';
import './WaveformWidget.css';

const stop = event => event.stopPropagation();
const formatMs = ms => ms === null ? '—' : ms.toLocaleString(undefined, { maximumFractionDigits: 3 });
const formatRate = fs => fs === null ? '—' : fs.toLocaleString(undefined, { maximumFractionDigits: 2 });
const formatValue = x => Number.isFinite(x) ? Number(x.toPrecision(4)).toString() : '—';

function ModeButtons({ mode, paused, setMode, togglePause, canPause }) {
  return <div className="scope-mode-buttons nodrag nopan nowheel"
    onPointerDown={stop} onMouseDown={stop} onClick={stop} onDoubleClick={stop} onWheel={stop} onKeyDown={stop}>
    <button type="button" aria-pressed={mode === 'trigger'} disabled={paused}
      title={$t('自动寻找满足触发条件的真实窗口')}
      onClick={() => setMode('trigger')}>{$t('触发')}</button>
    <button type="button" aria-pressed={mode === 'latest'} disabled={paused}
      title={$t('只显示最近的真实窗口，不拼接轮询数据')}
      onClick={() => setMode('latest')}>{$t('最新')}</button>
    <button type="button" aria-pressed={paused} disabled={!canPause && !paused}
      title={$t('仅暂停波形显示，模型继续运行')}
      onClick={togglePause}>{paused ? $t('继续') : $t('暂停')}</button>
  </div>;
}

/**
 * A scope over one native consecutive channel-0 publication (1023-sample
 * capacity). Polling windows overlap; no concatenation or simulated time.
 * The enlarged monitor is provided by OrpheusNode and exposes every control.
 */
export default function WaveformWidget({ data, large, monitor, active = true }) {
  const raw = data.probe?.waveform;
  const fs = waveformSampleRate(data);
  const meta = data.probeMeta?.waveform;
  const generation = meta?.generation;
  const age = Number.isFinite(meta?.age_ms) ? meta.age_ms : null;
  const oldSession = !!data.probeRunning && !!data.currentProbeSession && data.probeSession !== data.currentProbeSession;
  const stale = oldSession || !!meta?.stale || !!meta?.error;
  const availableCount = Array.isArray(raw) ? Math.min(raw.length, WAVEFORM_CAPACITY) : 0;
  const [settings, setSettings] = useMonitorField(monitor, 'scope.settings', DEFAULT_SCOPE_SETTINGS);
  const [paused, setPaused] = useMonitorField(monitor, 'scope.paused', false);
  const [scope, setScope] = useMonitorField(monitor, 'scope.frame', () => advanceScopeRead(null, raw, fs, DEFAULT_SCOPE_SETTINGS, false, meta, data.probeSession));
  const options = scopeTimebases(paused ? scope.frame.sourceCount : availableCount, paused ? scope.frame.fs : fs);
  const timebase = options.some(option => option.value === settings.timebase) ? settings.timebase : 'auto';

  React.useEffect(() => {
    if (active) setScope(previous => advanceScopeRead(previous, raw, fs, { ...settings, timebase }, paused, meta, data.probeSession));
  }, [raw, fs, settings, timebase, paused, active, setScope, meta, data.probeSession]);

  const set = (key, value) => setSettings(previous => ({ ...previous, [key]: value }));
  const setNumber = (key, event, min = -Infinity, max = Infinity) => {
    const value = event.target.valueAsNumber;
    if (Number.isFinite(value) && min <= value && value <= max) set(key, value);
  };

  const frame = scope.frame;
  const vertical = scope.vertical.range;
  const peak = frame.stats.peak;
  const clipped = peak !== null && peak > vertical;
  const hasWaveform = !oldSession && frame.values.length >= 2 && frame.stats.valid > 0;
  const label = paused ? $t('显示冻结') : {
    triggered: $t('已触发'), hold: $t('保持上一触发窗'),
    auto: $t('自动：无完整触发窗'), latest: $t('最新窗'), empty: $t('等待有效波形'),
  }[scope.status];
  const status = paused ? 'paused' : scope.status;
  const compactLabel = { paused: $t('冻结'), triggered: $t('已触发'), hold: $t('保持'),
    auto: $t('自动'), latest: $t('最新'), empty: $t('等待') }[status];
  const series = hasWaveform ? [{
    id: 'waveform', label: 'Ch1 (0)', type: 'waveform', data: frame.values,
    color: '#65d9ff', width: large ? 1.5 : 1.1,
  }] : [];

  return <div className={'probe-body scope-widget' + (large ? ' scope-widget-large' : '')}
    data-scope-state={status}>
    <div className="scope-status-row" title={$t('通道 0（第一通道），最近连续缓存；采集启动时可能含前补零')}>
      <span className="scope-channel">Ch1 (0)</span>
      <span className={'scope-state scope-state-' + status} title={label}>{large ? label : compactLabel}</span>
      <span className="scope-rate">{frame.fs !== null ? formatRate(frame.fs) + ' Hz' : $t('采样率未知')}</span>
    </div>
    <div className={'scope-freshness'+(stale?' stale':'')} data-probe-generation={Number.isSafeInteger(generation)?generation:''}
      title={meta?.error || $t('读取代次是成功 Bridge 读取的序号，不是采样帧序号。保持或暂停时显示的是较早读取的窗口。')}>
      {!data.probeRunning ? $t('已停止或离线记录') : oldSession ? $t('等待当前会话首次读取') : meta ? stale ? $t('读取陈旧') : $t('读取正常') : $t('宿主未提供读取状态')}
      {Number.isSafeInteger(generation) && ' · #' + generation}
      {age!==null && ' · ' + Math.round(age) + ' ms'}
      {(scope.status==='hold'||paused) && Number.isSafeInteger(scope.displayedGeneration) && ' · ' + $t('显示 #{0}',[scope.displayedGeneration])}
    </div>
    <Plot
      variant={large ? 'panel' : 'node'}
      series={series}
      x={{
        label: large ? (frame.triggerAt !== null ? $t('相对触发时刻') : $t('相对最新样本')) : undefined,
        unit: frame.unit === 'ms' ? 'ms' : $t('样本'),
        scale: 'linear',
        domain: frame.domain,
      }}
      y={{ label: large ? $t('幅值') : undefined, scale: 'linear', domain: [-vertical, vertical] }}
      emptyText={$t('等待有效波形数据')}
      legend={false}
    />
    <div className="scope-summary-row">
      <span title={$t('真实显示窗口样本数 / 当前连续缓存长度；启动时可能前补零')}>
        {frame.values.length}/{frame.sourceCount} {$t('样本')}
        {frame.spanMs !== null ? ' · ' + formatMs(frame.spanMs) + ' ms' : ''}
      </span>
      <span className={clipped ? 'scope-clipped' : ''} title={$t('显示纵轴范围，超限只裁剪显示，不修改数据')}>
        ±{formatValue(vertical)}{clipped ? ' · ' + $t('超出显示范围') : ''}
      </span>
    </div>
    <ModeButtons mode={settings.mode} paused={paused} setMode={value => set('mode', value)}
      togglePause={() => setPaused(previous => !previous)} canPause={hasWaveform}/>
    {large && <div className="scope-settings nodrag nopan nowheel"
      onPointerDown={stop} onMouseDown={stop} onClick={stop} onDoubleClick={stop} onWheel={stop} onKeyDown={stop}>
      <fieldset disabled={paused}>
        <legend>{$t('水平时基')}</legend>
        <label>{$t('显示跨度')}
          <select aria-label={$t('显示跨度')} value={timebase} onChange={event => set('timebase', event.target.value)}>
            {options.map(option => <option key={option.value} value={option.value}>{option.label ||
              (option.value === 'auto' ? $t('自动（约半个窗口）') : $t('整个缓存'))}</option>)}
          </select>
        </label>
        <span className="scope-detail">
          {frame.sourceCount} / {WAVEFORM_CAPACITY} {$t('样本缓存')}
          {frame.sourceSpanMs !== null ? ' · ' + formatMs(frame.sourceSpanMs) + ' ms' : ' · ' + $t('采样率未知')}
        </span>
      </fieldset>
      <fieldset disabled={paused || settings.mode !== 'trigger'}>
        <legend>{$t('触发条件')}</legend>
        <label>{$t('方向')}
          <select aria-label={$t('触发方向')} value={settings.slope} onChange={event => set('slope', event.target.value)}>
            <option value="rising">↑ {$t('上升沿')}</option><option value="falling">↓ {$t('下降沿')}</option>
          </select>
        </label>
        <label>{$t('触发电平')}
          <input aria-label={$t('触发电平')} type="number" step="0.01" value={settings.level}
            onChange={event => setNumber('level', event)}/>
        </label>
        <label>{$t('迟滞')}
          <input aria-label={$t('触发迟滞')} type="number" min="0" step="0.001" value={settings.hysteresis}
            onChange={event => setNumber('hysteresis', event, 0)}/>
        </label>
        <span className="scope-detail">25% {$t('预触发')}</span>
      </fieldset>
      <fieldset disabled={paused}>
        <legend>{$t('垂直量程')}</legend>
        <label>{$t('量程')}
          <select aria-label={$t('垂直量程')} value={settings.vertical} onChange={event => set('vertical', event.target.value)}>
            <option value="fixed">±1 {$t('固定')}</option>
            <option value="auto">{$t('自动（稳定量程）')}</option>
          </select>
        </label>
        <span className="scope-detail">Min {formatValue(frame.stats.min)} · Max {formatValue(frame.stats.max)}
          {' · Peak ' + formatValue(frame.stats.peak)}</span>
        <span className="scope-detail">{frame.values.length - frame.stats.valid} {$t('无效样本（断线显示）')}</span>
      </fieldset>
      <p className="scope-note">{$t('每次只使用一个连续缓存，不拼接轮询返回。启动时缓存可能前补零；未解析采样率时仅显示样本轴。暂停与触发保持只冻结显示，不暂停模型。')}</p>
    </div>}
  </div>;
}
