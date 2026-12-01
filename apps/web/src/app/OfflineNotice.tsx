import { texts, useOnline } from "../shared";
import styles from "./OfflineNotice.module.css";

/**
 * A discreet «sin conexión» in the frame while the device has no network. It goes by itself
 * when the network is back, as Query reads again what it was waiting for. The live region is
 * always there, so a screen reader hears the notice when it appears.
 */
export function OfflineNotice() {
  const online = useOnline();
  return <div role="status">{!online && <span className={styles.notice}>{texts.offline}</span>}</div>;
}
