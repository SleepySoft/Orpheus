import { useEffect, useState } from 'react';
import * as api from './api';
import { t as $t } from './i18n';

// 只读预览独立于编译、保存和 Task 绑定预检；不能用别的版本的结果填当前窗口。
export default function useClockTimingPreview({ open, project, snapshot, blocked, existing, draftKey, modelId = null }) {
  const [reply, setReply] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const matches = !blocked && !!snapshot && reply?.snapshot === snapshot && reply.draftKey === draftKey && reply.modelId === modelId;
  const timing = existing || (matches ? reply.timing : null);
  const error = !existing && matches && reply.error ? reply.error : '';
  useEffect(() => {
    if (!open) setReply((previous) => previous?.error ? null : previous);
  }, [open]);
  useEffect(() => {
    if (!open || !project || snapshot?.name !== project || !snapshot.revision || blocked || timing || (error && reply.attempt === attempt)) return;
    const controller = new AbortController();
    const options = draftKey === null ? { signal: controller.signal }
      : { document: JSON.parse(draftKey), signal: controller.signal };
    api.getProjectTiming(project, modelId ? { ...options, modelId } : options).then((data) => {
      if (controller.signal.aborted) return;
      if (draftKey === null && data?.project_revision != null && data.project_revision !== snapshot.revision) {
        setReply({ snapshot, modelId, draftKey, attempt, error: $t('当前磁盘版本已变化，请重新加载工程。') });
        return;
      }
      setReply({ snapshot, modelId, draftKey, attempt, timing: data });
    }).catch((failure) => {
      if (!controller.signal.aborted) {
        const detail = api.errorDetail(failure);
        setReply({ snapshot, modelId, draftKey, attempt,
          error: typeof detail === 'string' ? detail : JSON.stringify(detail) });
      }
    });
    return () => controller.abort();
  }, [open, project, snapshot, blocked, modelId, draftKey, timing, error, attempt, reply]);
  return { timing, error: error && reply.attempt === attempt ? error : '',
    refresh: () => setAttempt((value) => value + 1) };
}
