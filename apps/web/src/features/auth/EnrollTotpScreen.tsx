import { errorKind, texts } from "../../shared";
import { AuthScreen } from "./AuthScreen";
import { CopyKeyButton } from "./CopyKeyButton";
import styles from "./EnrollTotpScreen.module.css";
import { TotpCodeForm } from "./TotpCodeForm";
import { authenticatorUri } from "./totp";
import { useTotpEnrollment } from "./useAuth";

export function EnrollTotpScreen() {
  const enrollment = useTotpEnrollment();
  const appLink = enrollment.data === undefined ? null : authenticatorUri(enrollment.data.uri);
  return (
    <AuthScreen title={texts.auth.enrollTitle} signOut focusTitle>
      {enrollment.data !== undefined ? (
        <>
          <p>{texts.auth.enrollSteps}</p>
          {appLink !== null && (
            <a className={styles.openApp} href={appLink}>
              {texts.auth.enrollOpenApp}
            </a>
          )}
          <p className={styles.secret}>
            {texts.auth.enrollSecret} <code className={styles.key}>{enrollment.data.secret}</code>
          </p>
          <CopyKeyButton secret={enrollment.data.secret} />
          <p className={styles.qrHint}>{texts.auth.enrollQrHint}</p>
          <img
            className={styles.qr}
            src={enrollment.data.qrCode}
            alt={texts.auth.enrollQrAlt}
            width={200}
            height={200}
          />
          <TotpCodeForm factorId={enrollment.data.factorId} />
        </>
      ) : enrollment.isError ? (
        <>
          <p role="alert">{texts.errors[errorKind(enrollment.error)]}</p>
          <button type="button" onClick={() => void enrollment.refetch()}>
            {texts.retry}
          </button>
        </>
      ) : (
        <p>{texts.loading}</p>
      )}
    </AuthScreen>
  );
}
