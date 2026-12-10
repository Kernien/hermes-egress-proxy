package procs

import (
	"reflect"
	"testing"
)

func TestDescendantsFromParentMapIncludesTransitiveChildren(t *testing.T) {
	parent := map[uint32]uint32{
		2: 1,
		3: 2,
		4: 3,
		5: 9,
	}
	got := descendantsFromParentMap(parent, 1)
	want := map[uint32]bool{1: true, 2: true, 3: true, 4: true}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("descendantsFromParentMap() = %#v, want %#v", got, want)
	}
}

func TestDescendantsFromParentMapSupportsMultipleRoots(t *testing.T) {
	parent := map[uint32]uint32{
		2: 1,
		4: 3,
		5: 4,
	}
	got := descendantsFromParentMap(parent, 1, 3)
	want := map[uint32]bool{1: true, 2: true, 3: true, 4: true, 5: true}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("descendantsFromParentMap() = %#v, want %#v", got, want)
	}
}
