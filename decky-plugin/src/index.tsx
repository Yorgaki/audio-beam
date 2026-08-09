import {
  ButtonItem,
  Field,
  PanelSection,
  PanelSectionRow,
  ToggleField,
  staticClasses,
} from "@decky/ui";
import { callable, definePlugin } from "@decky/api";
import { useEffect, useState } from "react";
import { FaHeadphones } from "react-icons/fa";

interface StatusResponse {
  enabled: boolean;
  pin: string | null;
  streaming: boolean;
  client_name: string | null;
  control_port: number;
  local_playback: boolean;
}

const enableStreaming = callable<[], StatusResponse>("enable_streaming");
const disableStreaming = callable<[], StatusResponse>("disable_streaming");
const getStatus = callable<[], StatusResponse>("get_status");
const regeneratePin = callable<[], StatusResponse>("regenerate_pin");
const setLocalPlayback = callable<[boolean], StatusResponse>("set_local_playback");

const STATUS_POLL_INTERVAL_MS = 2000;

function statusText(status: StatusResponse | null): string {
  if (!status?.enabled) return "Off";
  if (status.streaming) return `Streaming to ${status.client_name ?? "connected device"}`;
  return "Waiting for a Mac to connect…";
}

function Content() {
  const [status, setStatus] = useState<StatusResponse | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const refresh = async () => {
      try {
        const next = await getStatus();
        if (!cancelled) setStatus(next);
      } catch (err) {
        console.error("AudioBeam: failed to fetch status", err);
      }
    };
    refresh();
    const interval = setInterval(refresh, STATUS_POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, []);

  const withBusy = async (action: () => Promise<StatusResponse>) => {
    setBusy(true);
    try {
      setStatus(await action());
    } catch (err) {
      console.error("AudioBeam: action failed", err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <PanelSection title="AudioBeam">
      <PanelSectionRow>
        <ToggleField
          label="Stream audio to Mac"
          checked={!!status?.enabled}
          disabled={busy || status === null}
          onChange={(value) => withBusy(() => (value ? enableStreaming() : disableStreaming()))}
        />
      </PanelSectionRow>

      <PanelSectionRow>
        <Field label="Status">{statusText(status)}</Field>
      </PanelSectionRow>

      {status?.enabled && !status?.streaming && status?.pin && (
        <PanelSectionRow>
          <Field label="Pairing PIN">{status.pin}</Field>
        </PanelSectionRow>
      )}

      {status?.enabled && (
        <>
          <PanelSectionRow>
            <ToggleField
              label="Also play on Deck speakers"
              checked={!!status?.local_playback}
              disabled={busy}
              onChange={(value) => withBusy(() => setLocalPlayback(value))}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy} onClick={() => withBusy(regeneratePin)}>
              Regenerate PIN
            </ButtonItem>
          </PanelSectionRow>
        </>
      )}
    </PanelSection>
  );
}

export default definePlugin(() => {
  return {
    name: "AudioBeam",
    titleView: <div className={staticClasses.Title}>AudioBeam</div>,
    content: <Content />,
    icon: <FaHeadphones />,
  };
});
