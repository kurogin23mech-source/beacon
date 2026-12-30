package main

import (
	"go/ast"
	"go/parser"
	"go/token"
	"sort"
	"strings"
	"testing"
)

func TestVerdictReturnsOnlyRegisteredReasons(t *testing.T) {
	fset := token.NewFileSet()
	f, err := parser.ParseFile(fset, "jump.go", nil, 0)
	if err != nil {
		t.Fatalf("jump.go を読めない: %v", err)
	}

	registered := map[string]bool{}
	for _, r := range AllJumpBlockedReasons {
		registered[r] = true
	}

	var returned []string
	for _, decl := range f.Decls {
		fn, ok := decl.(*ast.FuncDecl)
		if !ok || fn.Name.Name != "jumpVerdictKind" || fn.Body == nil {
			continue
		}
		ast.Inspect(fn.Body, func(n ast.Node) bool {
			ret, ok := n.(*ast.ReturnStmt)
			if !ok || len(ret.Results) != 2 {
				return true
			}
			switch v := ret.Results[1].(type) {
			case *ast.Ident:
				returned = append(returned, v.Name)
			case *ast.BasicLit:
				if v.Kind == token.STRING && v.Value != `""` {
					returned = append(returned, "リテラル "+v.Value)
				}
			}
			return true
		})
	}
	if len(returned) == 0 {
		t.Fatal("jumpVerdictKind の return を 1 つも拾えなかった — " +
			"関数名か返り値の形が変わったなら、この歩き方も直すこと " +
			"(拾えないまま緑になるのが最悪の壊れ方)")
	}

	allowedIdents := map[string]bool{
		"envBlocked": true,
	}
	for name, konst := range reasonConstantsByName(t, f) {
		if registered[konst] {
			allowedIdents[name] = true
		}
	}

	var bad []string
	for _, r := range returned {
		if !allowedIdents[r] {
			bad = append(bad, r)
		}
	}
	sort.Strings(bad)
	if len(bad) > 0 {
		t.Errorf("jumpVerdictKind が、AllJumpBlockedReasons に載っていない理由を"+
			"返しています: %v\n"+
			"  理由を足すときは AllJumpBlockedReasons にも入れること。入れないと "+
			"page.html の対応表との突合 (TestJumpBlockedLiteralMatchesPage) も"+
			"素通りし、画面が生の値をそのまま出す。", bad)
	}
}

func reasonConstantsByName(t *testing.T, f *ast.File) map[string]string {
	t.Helper()
	out := map[string]string{}
	for _, decl := range f.Decls {
		gd, ok := decl.(*ast.GenDecl)
		if !ok || gd.Tok != token.CONST {
			continue
		}
		for _, spec := range gd.Specs {
			vs, ok := spec.(*ast.ValueSpec)
			if !ok {
				continue
			}
			for i, name := range vs.Names {
				if i >= len(vs.Values) {
					continue
				}
				lit, ok := vs.Values[i].(*ast.BasicLit)
				if !ok || lit.Kind != token.STRING {
					continue
				}
				out[name.Name] = strings.Trim(lit.Value, `"`)
			}
		}
	}
	return out
}
