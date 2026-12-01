import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { SignInScreen } from "./SignInScreen";
import { FakeAuth } from "./testing";
import { AuthContext } from "./useAuth";

function screen(sessionExpired: boolean) {
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <AuthContext value={new FakeAuth()}>
        <SignInScreen sessionExpired={sessionExpired} />
      </AuthContext>
    </QueryClientProvider>,
  );
}

describe("SignInScreen", () => {
  it("says what Twochi is under its name", () => {
    expect(screen(false)).toContain("Una mascota virtual para dos");
  });

  it("has the notice region on the first paint but empty: its text goes in after mount, so it is announced", () => {
    const html = screen(true);

    expect(html).toMatch(/<p[^>]*role="status"[^>]*><\/p>/);
    expect(html).not.toContain("Tu sesión ha caducado");
  });
});
