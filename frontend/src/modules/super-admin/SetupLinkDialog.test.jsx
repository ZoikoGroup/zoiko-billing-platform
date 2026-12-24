import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { axe } from "../../test/a11y";
import SetupLinkDialog, { SEND_PRIVATELY } from "./SetupLinkDialog";

const DATA = { link: "https://x.test/reset-password?token=abc", email: "new@zoikogroup.com", kind: "setup", emailed: true };

describe("SetupLinkDialog", () => {
  afterEach(() => { cleanup(); vi.restoreAllMocks(); });

  it("renders nothing without a link", () => {
    const { container } = render(<SetupLinkDialog data={null} onClose={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the link and the private-sending warning, and copies the link", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    render(<SetupLinkDialog data={DATA} onClose={() => {}} />);
    expect(screen.getByTestId("setup-link-warning")).toHaveTextContent(SEND_PRIVATELY);
    expect(screen.getByLabelText("Setup link")).toHaveValue(DATA.link);
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(DATA.link));
    expect(await screen.findByText("Link copied.")).toBeInTheDocument();
  });

  it("says the email could not be sent when it failed, and never mentions a password value", () => {
    render(<SetupLinkDialog data={{ ...DATA, emailed: false }} onClose={() => {}} />);
    expect(screen.getByText(/The email could not be sent, so copy this link/)).toBeInTheDocument();
    expect(screen.getByText(/no password is shown or set/)).toBeInTheDocument();
  });

  it("the invitation variant has its own title", () => {
    render(<SetupLinkDialog data={{ ...DATA, kind: "invite" }} onClose={() => {}} />);
    expect(screen.getByText("Invitation link", { selector: "h2, h3, [role=heading]" })).toBeInTheDocument();
  });

  it("Done closes it", () => {
    const onClose = vi.fn();
    render(<SetupLinkDialog data={DATA} onClose={onClose} />);
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(onClose).toHaveBeenCalled();
  });

  it("has no accessibility violations", async () => {
    render(<SetupLinkDialog data={DATA} onClose={() => {}} />);
    expect(await axe(document.body)).toHaveNoViolations();
  });
});
