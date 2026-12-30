import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../../service/api", () => ({ api: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } }));
vi.mock("../../../utils/logoLoads", () => ({ pictureLoads: vi.fn() }));
import { api } from "../../../service/api";
import { pictureLoads } from "../../../utils/logoLoads";
import LogoField from "./LogoField";
import { isUploadedLogo } from "../../../service/logoService";

const OURS = `${window.location.origin}/api/v1/public/logos/AbCdEfGhIjKlMnOpQrStUvWx?v=1`;
const Page = ({ start = "", kind = "company" }) => {
  const [url, setUrl] = useState(start);
  return <LogoField kind={kind} value={url} onSaved={setUrl}><input aria-label="Logo URL" value={url} readOnly /></LogoField>;
};
const file = (size = 10) => new File([new Uint8Array(size)], "logo.png", { type: "image/png" });
const choose = (f) => fireEvent.change(screen.getByLabelText(/Choose a/), { target: { files: [f] } });
beforeEach(() => { vi.clearAllMocks(); pictureLoads.mockResolvedValue(true); });
afterEach(cleanup);

it("only a logo address on the app's or the API's domain counts as uploaded (item 330)", () => {
  const path = "/api/v1/public/logos/AbCdEfGhIjKlMnOpQrStUvWx?v=1", app = "https://app.example.com", at = (h) => isUploadedLogo(`https://${h}${path}`, app, "");
  expect(at("app.example.com")).toBe(true);
  expect(at("api.example.com")).toBe(true);
  expect(isUploadedLogo(`https://backend.example.net${path}`, app, "https://backend.example.net")).toBe(true);
  for (const other of ["evil.example", "app.example.com.evil.example", "app.example.com@evil.example"]) expect(at(other)).toBe(false);
  expect(isUploadedLogo("https://app.example.com/logo.png", app, "")).toBe(false);
  expect(isUploadedLogo("", app, "")).toBe(false);
});

it("asks the server about a logo address on a domain it does not know", async () => {
  const far = "https://backend.example.net/api/v1/public/logos/AbCdEfGhIjKlMnOpQrStUvWx?v=1";
  api.get.mockResolvedValue({ uploaded: true, url: far });
  render(<Page start={far} />);
  expect(await screen.findByRole("img", { name: "Your logo" })).toHaveAttribute("src", far);
  expect(api.get).toHaveBeenCalledWith("/api/v1/logos/company");
  cleanup();
  api.get.mockResolvedValue({ uploaded: false, url: far });                    // a link somebody typed stays a link
  render(<Page start={far} />);
  await waitFor(() => expect(api.get).toHaveBeenCalledTimes(2));
  expect(screen.getByLabelText("Logo URL")).toBeInTheDocument();
});

describe("a logo as a file (item 312)", () => {
  it("uploads, shows the picture with Replace and Remove, and says when the empty space was cut off", async () => {
    api.post.mockResolvedValue({ url: OURS, trimmed: true });
    render(<Page />);
    expect(screen.getByLabelText("Logo URL")).toBeInTheDocument();                // the link stays possible
    choose(file());
    expect(await screen.findByRole("img", { name: "Your logo" })).toHaveAttribute("src", OURS);
    expect(api.post.mock.calls[0][0]).toBe("/api/v1/logos/company");
    expect(api.post.mock.calls[0][1].get("file").name).toBe("logo.png");
    expect(await screen.findByRole("status")).toHaveTextContent("We cut off the empty space around it.");
    expect(screen.getByRole("button", { name: "Replace" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Logo URL")).toBeNull();                       // the long address is not for reading
  });

  it("says so when the saved picture does not load from its public address (item 345)", async () => {
    pictureLoads.mockResolvedValue(false);
    api.post.mockResolvedValue({ url: OURS, trimmed: true });
    render(<Page />);
    choose(file());
    expect(await screen.findByRole("alert")).toHaveTextContent("Saved, but the picture can't be shown right now. Tell Zoiko support.");
    expect(pictureLoads).toHaveBeenCalledWith(OURS);
    expect(screen.queryByRole("status")).toBeNull();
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
