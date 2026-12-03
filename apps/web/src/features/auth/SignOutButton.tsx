import { ConfirmAction, failureText, texts } from "../../shared";
import styles from "./SignOutButton.module.css";
import { useSignOut } from "./useAuth";

// One tap too many would mean signing in again with the authenticator's code, so leaving asks
// first, as every confirmation of the app does (ConfirmAction): the safe answer first and with
// the focus, and «Sí, cerrar sesión» after it.
export function SignOutButton() {
  const signOut = useSignOut();
  const failure = signOut.isError ? failureText(signOut.error) : null;

  return (
    <div className={styles.signOut}>
      <ConfirmAction
        label={texts.auth.signOut}
        name={texts.auth.signOut}
        triggerClassName={styles.button}
        className={styles.ask}
        question={texts.auth.signOutAsk}
        hint={texts.auth.signOutWarning}
        keep={texts.auth.signOutKeep}
        confirm={texts.auth.signOutConfirm}
        busy={signOut.isPending}
        onConfirm={() => {
          signOut.mutate();
        }}
      />
      {failure !== null && <p role="alert">{failure}</p>}
    </div>
  );
}
