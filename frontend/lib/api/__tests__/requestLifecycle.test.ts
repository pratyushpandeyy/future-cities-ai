import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

import {
  BackendApiError,
  fetchBackendJson,
  fetchUrbanWardDetail,
  isIntentionalAbortError,
  sharedApiCache,
} from "../index";

const FRONTEND_ROOT = path.resolve(__dirname, "../../..");

function readFrontendSource(relPath: string): string {
  const direct = path.join(FRONTEND_ROOT, relPath);
  if (fs.existsSync(direct)) {
    return fs.readFileSync(direct, "utf8");
  }
  return fs.readFileSync(path.resolve(process.cwd(), relPath), "utf8");
}

test("1. Intentional external AbortSignal throws isAborted=true (not timeout or network error)", async () => {
  sharedApiCache.clear();
  const caller = new AbortController();

  const slowFetch: typeof fetch = (_input, init) =>
    new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener("abort", () => {
        reject(new DOMException("signal is aborted without reason", "AbortError"));
      });
    });

  const promise = fetchBackendJson(
    "/api/urban-wards/central_033?year=2070&scenario=ssp585&month=4",
    { method: "GET" },
    { baseUrl: "http://test-api", fetchImpl: slowFetch, signal: caller.signal, timeoutMs: 5_000 },
  );

  caller.abort();

  await assert.rejects(promise, (err: unknown) => {
    assert.ok(err instanceof BackendApiError);
    assert.equal(err.isAborted, true);
    assert.equal(err.isTimeout, false);
    assert.equal(err.isNetworkError, false);
    assert.equal(err.isServiceUnavailable, false);
    assert.equal(isIntentionalAbortError(err), true);
    assert.doesNotMatch(err.message, /signal is aborted without reason/i);
    return true;
  });
});

test("2. Genuine timeout throws isTimeout=true with clear retry message (not raw abort text)", async () => {
  sharedApiCache.clear();

  const hangingFetch: typeof fetch = (_input, init) =>
    new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener("abort", () => {
        reject(new DOMException("signal is aborted without reason", "AbortError"));
      });
    });

  await assert.rejects(
    fetchBackendJson(
      "/api/urban-wards/grid-scores?year=2070&scenario=ssp585&month=4",
      { method: "GET" },
      { baseUrl: "http://test-api", fetchImpl: hangingFetch, timeoutMs: 35 },
    ),
    (err: unknown) => {
      assert.ok(err instanceof BackendApiError);
      assert.equal(err.isTimeout, true);
      assert.equal(err.isAborted, false);
      assert.equal(err.status, 408);
      assert.equal(isIntentionalAbortError(err), false);
      assert.match(err.message, /timed out/i);
      assert.doesNotMatch(err.message, /signal is aborted without reason/i);
      return true;
    },
  );
});

test("3. Genuine network failure throws isNetworkError=true", async () => {
  sharedApiCache.clear();
  const offlineFetch: typeof fetch = async () => {
    throw new TypeError("Failed to fetch");
  };

  await assert.rejects(
    fetchBackendJson(
      "/api/urban-wards/central_033",
      { method: "GET" },
      { baseUrl: "http://test-api", fetchImpl: offlineFetch },
    ),
    (err: unknown) => {
      assert.ok(err instanceof BackendApiError);
      assert.equal(err.isNetworkError, true);
      assert.equal(err.isAborted, false);
      assert.equal(err.isTimeout, false);
      return true;
    },
  );
});

test("4. Ward switching during pending request: older request aborts silently and latest wins", async () => {
  sharedApiCache.clear();
  const ctrl1 = new AbortController();
  const ctrl2 = new AbortController();

  const mockFetch: typeof fetch = (input, init) => {
    const url = String(input);
    if (url.includes("central_033")) {
      return new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          reject(new DOMException("Aborted", "AbortError"));
        });
      });
    }
    return Promise.resolve(
      new Response(JSON.stringify({ ward: { gba_ward_uid: "east_021" } }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
  };

  let visibleError: string | null = null;
  let visibleWard: string | null = null;

  const p1 = fetchUrbanWardDetail(
    "central_033",
    { year: 2070, scenario: "ssp585", month: 4 },
    { baseUrl: "http://test-api", fetchImpl: mockFetch, signal: ctrl1.signal },
  )
    .then((d) => {
      visibleWard = d.ward.gba_ward_uid;
    })
    .catch((err) => {
      if (!isIntentionalAbortError(err)) {
        visibleError = String(err);
      }
    });

  // User switches ward immediately before first response returns
  ctrl1.abort();

  const p2 = fetchUrbanWardDetail(
    "east_021",
    { year: 2070, scenario: "ssp585", month: 4 },
    { baseUrl: "http://test-api", fetchImpl: mockFetch, signal: ctrl2.signal },
  ).then((d) => {
    visibleWard = d.ward.gba_ward_uid;
  });

  await Promise.all([p1, p2]);
  assert.equal(visibleError, null);
  assert.equal(visibleWard, "east_021");
});

test("5. Cold-start retry with bypassCache recovers after initial timeout", async () => {
  sharedApiCache.clear();
  let attempt = 0;
  const flakyFetch: typeof fetch = (_input, init) => {
    attempt += 1;
    if (attempt === 1) {
      return new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          reject(new DOMException("Aborted", "AbortError"));
        });
      });
    }
    return Promise.resolve(
      new Response(JSON.stringify({ ward: { gba_ward_uid: "central_033" } }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
  };

  await assert.rejects(
    fetchUrbanWardDetail(
      "central_033",
      { year: 2070, scenario: "ssp585", month: 4 },
      { baseUrl: "http://test-api", fetchImpl: flakyFetch, timeoutMs: 30 },
    ),
    (err: unknown) => err instanceof BackendApiError && err.isTimeout,
  );

  const recovered = await fetchUrbanWardDetail(
    "central_033",
    { year: 2070, scenario: "ssp585", month: 4 },
    { baseUrl: "http://test-api", fetchImpl: flakyFetch, bypassCache: true, timeoutMs: 2_000 },
  );
  assert.equal(recovered.ward.gba_ward_uid, "central_033");
});

test("6. ExploreWorkspace, WardDossierView, and urbanWardsClient wire AbortController and 60s cold-start timeout", () => {
  const wardsClientSrc = readFrontendSource("lib/api/urbanWardsClient.ts");
  assert.match(wardsClientSrc, /WARD_SCENARIO_TIMEOUT_MS = 60_000/);

  const exploreSrc = readFrontendSource("components/explore/ExploreWorkspace.tsx");
  assert.match(exploreSrc, /isIntentionalAbortError/);
  assert.match(exploreSrc, /controller\.abort\(\)/);
  assert.equal(
    (exploreSrc.match(/fetchWardInterventions\(/g) ?? []).length,
    1,
    "ExploreWorkspace must not duplicate fetchWardInterventions effect",
  );

  const dossierSrc = readFrontendSource("components/neighbourhood/WardDossierView.tsx");
  assert.match(dossierSrc, /isIntentionalAbortError/);
  assert.match(dossierSrc, /controller\.abort\(\)/);
  assert.equal(
    (dossierSrc.match(/fetchWardInterventions\(/g) ?? []).length,
    1,
    "WardDossierView must not duplicate fetchWardInterventions effect",
  );
});
