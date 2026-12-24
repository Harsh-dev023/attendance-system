import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(cleanup);
// jsdom has no media playback.
HTMLMediaElement.prototype.play = () => Promise.resolve();
