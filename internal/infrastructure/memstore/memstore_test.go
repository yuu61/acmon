package memstore

import "testing"

// TestLatest は未公開なら nil、公開後は最後に公開した値を返すことを検証する。
func TestLatest(t *testing.T) {
	t.Parallel()

	var l Latest[int]

	if p := l.Load(); p != nil {
		t.Errorf("empty: got %d, want nil", *p)
	}

	l.Publish(1)
	l.Publish(2)

	if p := l.Load(); p == nil || *p != 2 {
		t.Errorf("published: got %v, want 2", p)
	}
}
