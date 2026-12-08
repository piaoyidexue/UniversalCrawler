// 任务日志终端：黑色背景 + 等宽字体，按字节偏移增量轮询，支持自动滚屏。
// 用户向上滚动查看历史时暂停自动滚动，回到底部后恢复。
import { Button, Checkbox, Empty, Space } from "antd";
import { useCallback, useEffect, useRef, useState } from "react";

import client from "../api/client";
import type { TaskLogChunk } from "../api/types";

interface LogTerminalProps {
  taskId: number;
  taskRunning: boolean;
  pollIntervalMs?: number;
}

const TERMINAL_BG = "#1e1e1e";

export default function LogTerminal({
  taskId,
  taskRunning,
  pollIntervalMs = 2000,
}: LogTerminalProps) {
  const [content, setContent] = useState("");
  const [eof, setEof] = useState(false);
  const [autoScroll, setAutoScroll] = useState(true);
  const offsetRef = useRef(0);
  const autoScrollRef = useRef(true);
  const boxRef = useRef<HTMLDivElement>(null);
  const pollTimerRef = useRef<number | null>(null);

  autoScrollRef.current = autoScroll;

  const appendChunk = useCallback((chunk: string) => {
    setContent((prev) => prev + chunk);
    // 自动滚屏：在渲染后滚动到底部
    requestAnimationFrame(() => {
      if (autoScrollRef.current && boxRef.current) {
        boxRef.current.scrollTop = boxRef.current.scrollHeight;
      }
    });
  }, []);

  const poll = useCallback(async () => {
    try {
      const { data } = await client.get<TaskLogChunk>(
        `/api/v1/tasks/${taskId}/logs`,
        { params: { offset: offsetRef.current } },
      );
      offsetRef.current = data.next_offset;
      if (data.content) {
        appendChunk(data.content);
      }
      if (data.eof && !taskRunning) {
        // 文件已到末尾且任务不再运行（无新日志产出），停止轮询
        setEof(true);
        if (pollTimerRef.current !== null) {
          window.clearInterval(pollTimerRef.current);
          pollTimerRef.current = null;
        }
      }
    } catch {
      // 日志接口 404（尚无日志文件）等错误静默重试，不打断轮询
    }
  }, [taskId, taskRunning, appendChunk]);

  useEffect(() => {
    void poll();
    pollTimerRef.current = window.setInterval(() => void poll(), pollIntervalMs);
    return () => {
      if (pollTimerRef.current !== null) {
        window.clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
      }
    };
  }, [poll, pollIntervalMs]);

  const handleScroll = () => {
    const el = boxRef.current;
    if (!el) return;
    // 距离底部不足 24px 视为在底部，恢复自动滚屏
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
    setAutoScroll(atBottom);
  };

  const handleClear = () => {
    setContent("");
    offsetRef.current = 0;
    setEof(false);
    // 已停止的轮询（eof 停表）在清空后重新启动
    if (pollTimerRef.current === null) {
      void poll();
      pollTimerRef.current = window.setInterval(() => void poll(), pollIntervalMs);
    }
  };

  return (
    <div>
      <Space style={{ marginBottom: 8 }}>
        <Checkbox
          checked={autoScroll}
          onChange={(e) => setAutoScroll(e.target.checked)}
        >
          自动滚屏
        </Checkbox>
        <Button size="small" onClick={handleClear}>
          清空
        </Button>
        {eof && <span style={{ color: "#8c8c8c" }}>（已到文件末尾）</span>}
      </Space>
      <div
        ref={boxRef}
        onScroll={handleScroll}
        style={{
          background: TERMINAL_BG,
          color: "#d4d4d4",
          fontFamily: "Consolas, 'Courier New', monospace",
          fontSize: 12,
          lineHeight: 1.6,
          padding: 12,
          height: 480,
          overflow: "auto",
          whiteSpace: "pre-wrap",
          wordBreak: "break-all",
          borderRadius: 4,
        }}
      >
        {content.length > 0 ? (
          content
        ) : (
          <Empty
            description="暂无日志（任务运行后自动输出）"
            styles={{ image: { filter: "grayscale(1) opacity(0.5)" } }}
            style={{ marginTop: 160 }}
          />
        )}
      </div>
    </div>
  );
}
