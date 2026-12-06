package thermal

import (
	"os"
	"path/filepath"
	"testing"

	"acmon/internal/testkit"
)

// TestCelsius はミリ℃の整数（末尾の改行つき）を ℃ に直すこと、読めない・数値でないときは ok=false を検証する。
func TestCelsius(t *testing.T) {
	t.Parallel()

	dir := t.TempDir()
	write := func(name, body string) Sensor {
		p := filepath.Join(dir, name)
		if err := os.WriteFile(p, []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}

		return Sensor{path: p}
	}

	c, ok := write("temp", "48312\n").Celsius()
	if !ok {
		t.Fatal("ok = false for a valid file")
	}

	testkit.Approx(t, "celsius", c, 48.312, 1e-9)

	if _, ok := write("bad", "n/a\n").Celsius(); ok {
		t.Error("ok = true for a non-numeric file")
	}

	if _, ok := (Sensor{path: filepath.Join(dir, "missing")}).Celsius(); ok {
		t.Error("ok = true for a missing file")
	}

	if CPU().path != cpuZone {
		t.Errorf("CPU path = %s, want %s", CPU().path, cpuZone)
	}
}
