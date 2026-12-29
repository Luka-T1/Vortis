"""Late-bound Inventor objects whose type description is read once, from the local type library.

win32com asks the other process to describe every single object again, which costs
far more than the geometry itself. Here the object only says which type it is; the
members of that type are looked up locally. The real type is always
asked for, because a declared type (PartFeature) hides members of the derived one;
only plain geometry is taken as declared, and asked again when a member is missing.
"""
from __future__ import annotations

from types import MethodType

import pythoncom
from win32com.client import build
from win32com.client.dynamic import CDispatch

PLAIN = {"Faces", "Face", "Edges", "Edge", "EdgeCollection", "FaceCollection", "SurfaceEvaluator", "CurveEvaluator",
         "Point", "Point2d", "Vector", "UnitVector", "Box", "Vertex",
         "Matrix", "BSplineCurve", "BSplineSurface", "TransientGeometry", "TransientBRep", "TransientObjects",
         "SurfaceBodyDefinition", "LumpDefinitions", "LumpDefinition", "FaceShellDefinitions", "FaceShellDefinition",
         "FaceDefinitions", "FaceDefinition", "EdgeLoopDefinitions", "EdgeLoopDefinition", "EdgeUseDefinitions",
         "EdgeUseDefinition", "EdgeDefinitions", "EdgeDefinition", "VertexDefinitions", "VertexDefinition"}
_TYPES: dict = {}
_CODE: dict = {}        # compiled methods, by type and name
_PLAIN: dict = {}
_LIBS: dict = {}


def _local(ti, guid):
    """The same type description loaded in this process, or the remote one when that fails."""
    lib, _ = ti.GetContainingTypeLib()
    la = lib.GetLibAttr()
    key = (str(la[0]), la[3], la[4])
    if key not in _LIBS:
        try:
            _LIBS[key] = pythoncom.LoadRegTypeLib(la[0], la[3], la[4], la[1])
        except pythoncom.com_error:
            _LIBS[key] = None
    if _LIBS[key] is None:
        return ti
    try:
        return _LIBS[key].GetTypeInfoOfGuid(guid)
    except pythoncom.com_error:
        return ti


def _describe(ob):
    """(type attributes, (type info, type comp)) of the object's real type, or (None, None)."""
    try:
        ti = ob.GetTypeInfo()
        guid = ti.GetTypeAttr()[0]
    except pythoncom.com_error:
        return None, None
    return _known(str(guid), lambda: _local(ti, guid))


def _known(key, load):
    if key not in _TYPES:
        try:
            ti = load()
            attr = ti.GetTypeAttr()
            if attr[5] == pythoncom.TKIND_INTERFACE and attr[11] & pythoncom.TYPEFLAG_FDUAL:
                ti = ti.GetRefTypeInfo(ti.GetRefTypeOfImplType(-1))
                attr = ti.GetTypeAttr()
            _TYPES[key] = attr, (ti, ti.GetTypeComp())
        except pythoncom.com_error:
            _TYPES[key] = None, None
    return _TYPES[key]


def _declared(clsid):
    """The cached type behind a declared result, only when it is plain geometry."""
    key = str(clsid)
    if key not in _PLAIN:
        _PLAIN[key] = None
        for lib in filter(None, _LIBS.values()):
            try:
                ti = lib.GetTypeInfoOfGuid(clsid)
            except pythoncom.com_error:
                continue
            if ti.GetDocumentation(-1)[0] in PLAIN:
                _PLAIN[key] = _known(key, lambda: ti)
            break
    return _PLAIN[key]


class Remote(CDispatch):
    def __getattr__(self, attr):
        self.__dict__["_asked_"] = attr
        try:
            return super().__getattr__(attr)
        except AttributeError:
            if not self.__dict__.pop("_assumed_", False) or attr.startswith("_"):
                raise
            real = wrap(self._oleobj_)
            self.__dict__.update(_olerepr_=real._olerepr_, _lazydata_=real._lazydata_)
            return super().__getattr__(attr)
        finally:
            self.__dict__.pop("_asked_", None)

    def _wrap_dispatch_(self, ob, userName=None, returnCLSID=None):
        entry = self._olerepr_.propMapGet.get(self.__dict__.get("_asked_"))
        return wrap(ob, userName, returnCLSID or (entry and entry.resultCLSID))

    def _make_method_(self, name):
        public = build.MakePublicAttributeName(name)
        kind = self._lazydata_ and str(self._lazydata_[0].GetTypeAttr()[0])
        made = _CODE.get((kind, name)) if kind else None
        if made is None:
            code = "\n".join(self._olerepr_.MakeFuncMethod(self._olerepr_.mapFuncs[name], public, 0))
            space = {"Dispatch": wrap, "pythoncom": pythoncom, "LCID": 0}
            exec(compile(code, f"<Inventor {name}>", "exec"), space)
            made = space[public]
            if kind:
                _CODE[kind, name] = made
        self._builtMethods_[public] = made
        return MethodType(made, self)


def wrap(ob, name=None, declared=None):
    ob = getattr(ob, "_oleobj_", ob)
    plain = _declared(declared) if declared else None
    attr, lazy = plain or _describe(ob)
    item = build.DispatchItem() if attr is None else build.LazyDispatchItem(attr, None)
    out = Remote(ob, item, name, lazydata=lazy)
    out.__dict__["_assumed_"] = plain is not None
    return out


def enum_value(ob, enum: str, member: str) -> int:
    """A constant read from the type library itself, for values the API help does not print.
    An empty enum name looks in all of them."""
    ob = getattr(ob, "_oleobj_", ob)
    _describe(ob)
    libs = [lib for lib in _LIBS.values() if lib is not None] or [ob.GetTypeInfo().GetContainingTypeLib()[0]]
    for lib in libs:
        for i in range(lib.GetTypeInfoCount()):
            if lib.GetTypeInfoType(i) != pythoncom.TKIND_ENUM or (enum and lib.GetDocumentation(i)[0] != enum):
                continue
            ti = lib.GetTypeInfo(i)
            for j in range(ti.GetTypeAttr()[7]):
                var = ti.GetVarDesc(j)
                if ti.GetNames(var[0])[0] == member:
                    return int(var[1])
    raise LookupError(f"{enum}.{member} is not in the type library")
