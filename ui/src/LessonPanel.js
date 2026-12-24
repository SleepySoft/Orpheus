import React from 'react';
import { t as $t } from './i18n';

export default function LessonPanel({ lesson, result, checking, onCheck, onClose }) {
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal lesson-panel" onClick={(event) => event.stopPropagation()}>
        <h4>{lesson.title || $t('教学任务')}</h4>
        {lesson.description && <p>{lesson.description}</p>}
        <ol className="lesson-steps">
          {(lesson.steps || []).map((step, index) => (
            <li key={`${index}-${step.title || ''}`}>
              <strong>{step.title || $t("步骤 {0}", [index + 1])}</strong>
              {step.body && <p>{step.body}</p>}
            </li>
          ))}
        </ol>
        {result && (
          <div className={`lesson-results ${result.passed ? 'passed' : 'failed'}`}>
            <strong>{result.passed_count}/{result.total} {$t("项通过")}</strong>
            {(result.results || []).map((item) => (
              <div className="lesson-check" key={item.id}>
                <span className={item.passed ? 'lesson-pass' : 'lesson-fail'}>
                  {item.passed ? $t('通过') : $t('未通过')}
                </span>
                <span>{item.label}</span>
                <small>{item.detail}</small>
              </div>
            ))}
          </div>
        )}
        <div className="modal-actions">
          <button onClick={onClose}>{$t("关闭")}</button>
          <button className="primary" disabled={checking} onClick={onCheck}>
            {checking ? $t('检查中…') : $t('检查当前工程')}
          </button>
        </div>
      </div>
    </div>
  );
}
