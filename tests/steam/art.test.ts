import { describe, expect, it } from "vitest";
import { fitSize } from "../../src/steam/art";

describe("art sizes", () => {
  it("scales art larger than Steam's own down to fit, keeping its shape", () => {
    expect(fitSize("logo", 4808, 1390)).toEqual({ w: 1280, h: 370 });
    expect(fitSize("hero", 3840, 1240)).toEqual({ w: 1920, h: 620 });
    expect(fitSize("grid", 1200, 1800)).toEqual({ w: 600, h: 900 });
    expect(fitSize("logo", 500, 900)).toEqual({ w: 400, h: 720 });
  });

  it("leaves art that already fits at its own size", () => {
    expect(fitSize("logo", 690, 430)).toEqual({ w: 690, h: 430 });
    expect(fitSize("wide", 920, 430)).toEqual({ w: 920, h: 430 });
  });
});
