// Copies the dashboard page that the Python package also uses, so the local
// `margin dashboard` and the web dashboard are always the same page.
import { copyFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
copyFileSync(join(here, "../../margin/modules/dashboard.html"), join(here, "../src/dashboard.html"));
