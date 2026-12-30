import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../../service/api", () => ({ api: { post: vi.fn(), delete: vi.fn() } }));
import { api } from "../../../service/api";
import LogoField from "./LogoField";

const OURS = "https://app.example.com/api/v1/public/logos/AbCdEfGhIjKlMnOpQrStUvWx?v=1";
const Page = ({ start = "", kind = "company" }) => {
  const [url, setUrl] = useState(start);
  return <LogoField kind={kind} value={url} onSaved={setUrl}><input aria-label="Logo URL" value={url} readOnly /></LogoField>;
};
const file = (size = 10) => new File([new Uint8Array(size)], "logo.png", { type: "image/png" });
const choose = (f) => fireEvent.change(screen.getByLabelText(/Choose a/), { target: { files: [f] } });
beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

describe("a logo as a file (item 312)", () => {
  it("uploads, shows the picture with Replace and Remove, and says when the empty space was cut off", async () => {
    api.post.mockResolvedValue({ url: OURS, trimmed: true });
    render(<Page />);
    expect(screen.getByLabelText("Logo URL")).toBeInTheDocument();                // the link stays possible
    choose(file());
    expect(await screen.findByRole("img", { name: "Your logo" })).toHaveAttribute("src", OURS);
    expect(api.post.mock.calls[0][0]).toBe("/api/v1/logos/company");
    expect(api.post.mock.calls[0][1].get("file").name).toBe("logo.png");
    expect(screen.getByRole("status")).toHaveTextContent("We cut off the empty space around it.");
    expect(screen.getByRole("button", { name: "Replace" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Logo URL")).toBeNull();                       // the long address is not for reading
  });

  it("removes it and the link field is back", async () => {
    api.delete.mockResolvedValue({ url: null });
    render(<Page start={OURS} kind="invoice" />);
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(screen.getByLabelText("Logo URL")).toHaveValue(""));
    expect(api.delete).toHaveBeenCalledWith("/api/v1/logos/invoice");
  });

  it("a file over 1 MB isn't sent; what the server refuses is said", async () => {
    render(<Page />);
    choose(file(1024 * 1024 + 1));
    expect(screen.getByRole("alert")).toHaveTextContent("larger than 1 MB");
    expect(api.post).not.toHaveBeenCalled();
    api.post.mockRejectedValue(new Error("Choose a PNG or JPG picture."));
    choose(file());
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Choose a PNG or JPG picture."));
  });
});
