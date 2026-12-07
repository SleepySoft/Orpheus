import React from 'react';

export default function SignalLegend({ flowMode, showControlLinks, driveDisplay = 'wires' }) {
  return (
    <div className="signal-legend" aria-label="链路图例">
      <span className="legend-audio"><i />音频</span>
      {showControlLinks && <span className="legend-control"><i />控制</span>}
      {flowMode === 'task_sequence' && driveDisplay !== 'hidden'
        && <span className="legend-drive"><i />{driveDisplay === 'labels' ? '驱动（标签）' : '驱动（连线）'}</span>}
    </div>
  );
}
