import { describe, expect, it } from "vitest";
import { b64u, creationOptions, credentialToJSON, requestOptions } from "./webauthn";
describe("webauthn helpers", () => {
    it("base64url round trip without padding", () => {
        const bytes = new Uint8Array([0, 1, 250, 251, 252, 253, 254, 255]);
        const s = b64u.fromBuf(bytes.buffer);
        expect(s).toBe("AAH6-_z9_v8");
        expect(new Uint8Array(b64u.toBuf(s))).toEqual(bytes);
    });
    it("converts py_webauthn options to buffers", () => {
        const r = requestOptions({ challenge: "AAE", allowCredentials: [{ id: "Ag", type: "public-key" }], rpId: "localhost" });
        expect(new Uint8Array(r.challenge)).toEqual(new Uint8Array([0, 1]));
        expect(new Uint8Array(r.allowCredentials[0].id)).toEqual(new Uint8Array([2]));
        expect(r.rpId).toBe("localhost");
        const c = creationOptions({
            challenge: "AAE",
            user: { id: "MQ", name: "v", displayName: "v" },
            rp: { id: "localhost", name: "x" },
        });
        expect(new TextDecoder().decode(c.user.id)).toBe("1");
        expect(c.excludeCredentials).toEqual([]);
    });
    it("serialises a credential for the API", () => {
        const j = credentialToJSON({
            id: "abc",
            rawId: new Uint8Array([1]).buffer,
            type: "public-key",
            response: {
                clientDataJSON: new Uint8Array([2]).buffer,
                authenticatorData: new Uint8Array([3]).buffer,
                signature: new Uint8Array([4]).buffer,
                userHandle: null,
                getTransports: () => ["internal"],
            },
            getClientExtensionResults: () => ({}),
        });
        expect(j).toEqual({
            id: "abc",
            rawId: "AQ",
            type: "public-key",
            clientExtensionResults: {},
            response: { clientDataJSON: "Ag", authenticatorData: "Aw", signature: "BA", transports: ["internal"] },
        });
    });
});
