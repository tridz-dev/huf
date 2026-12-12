import test from "node:test";
import assert from "node:assert/strict";
await import("../huf_generated_workspace.js");
const { isGeneratedRoute, slug } = globalThis.huf_generatedWorkspace;

const names = ["Library Lending Desk"];

test("slug", () => assert.equal(slug("Library Lending Desk"), "library-lending-desk"));
test("generated workspace routes match", () => {
	assert.equal(isGeneratedRoute(["library-lending-desk"], names), true);
	assert.equal(isGeneratedRoute(["workspaces", "library-lending-desk"], names), false);
	assert.equal(isGeneratedRoute(["workspace", "Library%20Lending%20Desk"], names), true);
});
test("other routes do not match", () => {
	assert.equal(isGeneratedRoute(["home"], names), false);
	assert.equal(isGeneratedRoute(["book-loan"], names), false);
	assert.equal(isGeneratedRoute(["list", "library-lending-desk"], names), false);
	assert.equal(isGeneratedRoute([], names), false);
	assert.equal(isGeneratedRoute(["home"], []), false);
});

test("display casing", () => {
	const { sentence, plural } = globalThis.huf_generatedWorkspace;
	assert.equal(sentence("Loans Due This Week"), "Loans due this week");
	assert.equal(sentence("ISBN Lookup"), "ISBN lookup");
	assert.equal(plural("Book loan"), "Book loans");
	assert.equal(plural("Library category"), "Library categories");
});
