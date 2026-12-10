package engine

import "testing"

func TestCleanNameRemovesLegacyDisplaySuffix(t *testing.T) {
	tests := []struct {
		input string
		want  string
	}{
		{input: "python.exe  (+3)", want: "python.exe"},
		{input: "python.exe", want: "python.exe"},
		{input: "app  (+3) extra", want: "app"},
	}
	for _, test := range tests {
		if got := cleanName(test.input); got != test.want {
			t.Errorf("cleanName(%q) = %q, want %q", test.input, got, test.want)
		}
	}
}
