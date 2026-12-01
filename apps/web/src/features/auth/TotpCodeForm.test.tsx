import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { TotpCodeForm } from "./TotpCodeForm";
import { FakeAuth } from "./testing";
import { AuthContext } from "./useAuth";

function form() {
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <AuthContext value={new FakeAuth()}>
        <TotpCodeForm factorId="factor-1" />
      </AuthContext>
    </QueryClientProvider>,
  );
}

describe("TotpCodeForm", () => {
  it("asks for a code of six digits that the phone's keyboard and autofill know how to fill", () => {
    const html = form();

    expect(html).toContain('inputMode="numeric"');
    expect(html).toContain('autoComplete="one-time-code"');
    expect(html).toContain('maxLength="6"');
  });

  it("starts with no error linked to the field", () => {
    const html = form();

    expect(html).toContain('aria-invalid="false"');
    expect(html).not.toContain("aria-describedby");
  });
});
