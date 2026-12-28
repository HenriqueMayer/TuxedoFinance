import { expect, test } from "vitest";
import { deviceName } from "./device";

test("a device has the name of its browser and of its system", () => {
  const linux = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0";
  const phone =
    "Mozilla/5.0 (Linux; Android 16) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36";
  const edge =
    "Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36 Edg/140.0";
  expect(deviceName(linux)).toBe("Firefox, Linux");
  expect(deviceName(phone)).toBe("Chrome, Android");
  expect(deviceName(edge)).toBe("Edge, Windows");
  expect(deviceName("curl/8")).toBe("");
});
