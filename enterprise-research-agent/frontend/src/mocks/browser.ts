import { setupWorker } from "msw/browser";

import { handlers, seedDemoData } from "./handlers";

seedDemoData();

export const worker = setupWorker(...handlers);
