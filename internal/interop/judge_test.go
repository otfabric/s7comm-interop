package interop

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/otfabric/s7comm-interop/internal/s7client"
)

const compiled = "../../fixtures/compiled/"

func loadFixture(t *testing.T, id string) *CompiledFixture {
	t.Helper()
	fx, err := LoadCompiledFixture(compiled + id + ".compiled.json")
	if err != nil {
		t.Fatal(err)
	}
	return fx
}

// perfect builds the document of a client that saw exactly what fx expects.
func perfect(fx *CompiledFixture) *Observed {
	obs := &Observed{SchemaVersion: "1.0", Document: "client-result", Operation: "run-fixture", Outcome: s7client.OutcomeSuccess}
	obs.Implementation.Name = "peer"
	obs.Result.Fixture = fx.ID
	for i, exp := range fx.Expectations {
		seen := ObservedStep{Index: i, Operation: exp.Operation, Outcome: exp.WantOutcome,
			PDUSize: exp.NegotiatedPDU, BlockCounts: exp.BlockCounts}
		if exp.HasBytes {
			seen.BytesHex = hexOf(exp.WantBytes)
		}
		for _, it := range exp.Items {
			item := ObservedStep{Outcome: it.WantOutcome}
			if it.HasBytes {
				item.BytesHex = hexOf(it.WantBytes)
			}
			seen.Items = append(seen.Items, item)
		}
		if exp.Operation == "concurrent-read" {
			for range max(exp.Clients, 2) {
				seen.Clients = append(seen.Clients, ObservedStep{Outcome: exp.WantOutcome, BytesHex: seen.BytesHex})
			}
			seen.BytesHex = ""
		}
		obs.Result.Steps = append(obs.Result.Steps, seen)
	}
	return obs
}

func hexOf(b []byte) string {
	const digits = "0123456789abcdef"
	var s strings.Builder
	for _, c := range b {
		s.WriteByte(digits[c>>4])
		s.WriteByte(digits[c&15])
	}
	return s.String()
}

func TestJudgePassesWhatTheFixtureExpects(t *testing.T) {
	for _, id := range []string{"basic-db", "bit-access", "block-list", "concurrent-reads", "multi-item-read", "multi-item-read-only",
		"multi-item-write", "out-of-range", "pdu-negotiation", "reconnect-state", "word-lengths"} {
		fx := loadFixture(t, id)
		if j := Judge(fx, perfect(fx), "native"); j.Status != "pass" || j.Reason != "" || len(j.Steps) != len(fx.Expectations) {
			t.Errorf("%s: %s %q with %d steps", id, j.Status, j.Reason, len(j.Steps))
		}
	}
}

// Each change of a perfect document must fail, and the reason must name it.
func TestJudgeFailsAnyDifference(t *testing.T) {
	for _, tc := range []struct {
		name, fixture string
		change        func(*Observed)
		reason        string
	}{
		{"bytes", "basic-db", func(o *Observed) { o.Result.Steps[0].BytesHex = "ff" }, "step 0 read: got success ff"},
		{"outcome", "out-of-range", func(o *Observed) { o.Result.Steps[1].Outcome = "protocol-failure" }, "step 1 rejected-read: got protocol-failure, want address-out-of-range"},
		{"accepted", "out-of-range", func(o *Observed) { o.Result.Steps[3].Outcome = "success" }, "step 3 rejected-write: got success"},
		{"two steps", "out-of-range", func(o *Observed) { o.Result.Steps[1].Outcome = "refused"; o.Result.Steps[2].Outcome = "refused" }, "; step 2"},
		{"item bytes", "multi-item-read", func(o *Observed) { o.Result.Steps[0].Items[0].BytesHex = "" }, "step 0 multi-read"},
		{"item missing", "multi-item-read", func(o *Observed) { o.Result.Steps[0].Items = o.Result.Steps[0].Items[1:] }, "step 0 multi-read"},
		{"pdu", "pdu-negotiation", func(o *Observed) { o.Result.Steps[0].PDUSize = 240 }, "got success pdu=240, want success pdu=480"},
		{"count", "block-list", func(o *Observed) { o.Result.Steps[0].BlockCounts = nil }, "=missing"},
		{"one client differs", "concurrent-reads", func(o *Observed) { o.Result.Steps[0].Clients[1].BytesHex = "00" }, "step 0 concurrent-read"},
		{"one client short", "concurrent-reads", func(o *Observed) { o.Result.Steps[0].Clients = o.Result.Steps[0].Clients[1:] }, "step 0 concurrent-read"},
		{"step missing", "basic-db", func(o *Observed) { o.Result.Steps = o.Result.Steps[1:] }, "reports 1 steps"},
		{"other operation", "basic-db", func(o *Observed) { o.Result.Steps[0].Operation = "write" }, "reports step 0 write"},
		{"other fixture", "basic-db", func(o *Observed) { o.Result.Fixture = "x" }, `ran fixture "x"`},
		{"not run", "basic-db", func(o *Observed) { o.Outcome = "timeout" }, "did not run the fixture: timeout"},
	} {
		fx := loadFixture(t, tc.fixture)
		obs := perfect(fx)
		tc.change(obs)
		if j := Judge(fx, obs, "native"); j.Status != "fail" || !strings.Contains(j.Reason, tc.reason) {
			t.Errorf("%s: %s %q, want a fail with %q", tc.name, j.Status, j.Reason, tc.reason)
		}
	}
}

func TestJudgeUnsupportedIsNoPass(t *testing.T) {
	fx := loadFixture(t, "multi-item-write")
	obs := perfect(fx)
	obs.Result.Steps[0].Outcome = OutcomeClientUnsupported
	obs.Result.Steps[3].BytesHex = "00" // memory the skipped write should have changed
	if j := Judge(fx, obs, "native"); j.Status != "unsupported" || len(j.Steps) != 1 || !strings.Contains(j.Reason, "not judged") {
		t.Errorf("write not supported: %s %q, %d steps", j.Status, j.Reason, len(j.Steps))
	}

	fx = loadFixture(t, "multi-item-read")
	obs = perfect(fx)
	obs.Result.Steps[0].Outcome = OutcomeClientUnsupported
	if j := Judge(fx, obs, "native"); j.Status != "unsupported" || len(j.Steps) != len(fx.Expectations) {
		t.Errorf("read not supported: %s with %d steps", j.Status, len(j.Steps))
	}
	obs.Result.Steps[1].Items[0].Outcome = "refused" // a failure is not hidden
	if j := Judge(fx, obs, "native"); j.Status != "fail" {
		t.Errorf("read not supported and another step failed: %s", j.Status)
	}
}

func TestParseObserved(t *testing.T) {
	good, err := json.Marshal(perfect(loadFixture(t, "basic-db")))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := ParseObserved(good); err != nil {
		t.Errorf("valid document: %v", err)
	}
	for name, change := range map[string][2]string{
		"kind":           {`"client-result"`, `"capabilities"`},
		"major version":  {`"1.0"`, `"2.0"`},
		"operation":      {`"run-fixture"`, `"state"`},
		"implementation": {`"peer"`, `""`},
	} {
		if _, err := ParseObserved([]byte(strings.Replace(string(good), change[0], change[1], 1))); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
	if _, err := ParseObserved(nil); err == nil {
		t.Error("empty document: accepted")
	}
}
