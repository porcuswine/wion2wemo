"""CI-only capture of the empty app window. Does not scan Wi-Fi or access a plug."""
import ctypes as c
from pathlib import Path
import struct
import time
import zlib
import tkinter as tk
from gui import App


def capture(root,path):
    user=c.WinDLL('user32');gdi=c.WinDLL('gdi32')
    user.GetAncestor.argtypes=[c.c_void_p,c.c_uint];user.GetAncestor.restype=c.c_void_p
    user.GetWindowDC.argtypes=[c.c_void_p];user.GetWindowDC.restype=c.c_void_p
    user.GetWindowRect.argtypes=[c.c_void_p,c.c_void_p];user.PrintWindow.argtypes=[c.c_void_p,c.c_void_p,c.c_uint]
    user.ReleaseDC.argtypes=[c.c_void_p,c.c_void_p]
    for name,args in {'CreateCompatibleDC':[c.c_void_p],'CreateCompatibleBitmap':[c.c_void_p,c.c_int,c.c_int],
                      'SelectObject':[c.c_void_p,c.c_void_p]}.items():
        getattr(gdi,name).argtypes=args;getattr(gdi,name).restype=c.c_void_p
    gdi.GetDIBits.argtypes=[c.c_void_p,c.c_void_p,c.c_uint,c.c_uint,c.c_void_p,c.c_void_p,c.c_uint]
    gdi.DeleteObject.argtypes=[c.c_void_p];gdi.DeleteDC.argtypes=[c.c_void_p]
    hwnd=user.GetAncestor(root.winfo_id(),2);rectangle=(c.c_int32*4)();assert user.GetWindowRect(hwnd,c.byref(rectangle))
    width,height=rectangle[2]-rectangle[0],rectangle[3]-rectangle[1];assert 0<width<=4096 and 0<height<=4096
    dc=user.GetWindowDC(hwnd);memory=gdi.CreateCompatibleDC(dc);bitmap=gdi.CreateCompatibleBitmap(dc,width,height);old=gdi.SelectObject(memory,bitmap)
    try:
        assert user.PrintWindow(hwnd,memory,2),'Window capture failed'
        gdi.SelectObject(memory,old)
        header=struct.pack('<IiiHHIIiiII',40,width,-height,1,32,0,width*height*4,0,0,0,0)
        info=c.create_string_buffer(header+bytes(4));pixels=c.create_string_buffer(width*height*4)
        assert gdi.GetDIBits(memory,bitmap,0,height,pixels,info,0)==height
        data=pixels.raw;rows=[]
        for y in range(height):
            row=bytearray([0])
            for x in range(width):
                pos=(y*width+x)*4;row.extend((data[pos+2],data[pos+1],data[pos]))
            rows.append(bytes(row))
        def chunk(tag,payload):return struct.pack('!I',len(payload))+tag+payload+struct.pack('!I',zlib.crc32(tag+payload)&0xffffffff)
        png=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!IIBBBBB',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(b''.join(rows)))+chunk(b'IEND',b'')
        Path(path).write_bytes(png)
    finally:
        gdi.SelectObject(memory,old);gdi.DeleteObject(bitmap);gdi.DeleteDC(memory);user.ReleaseDC(hwnd,dc)


if __name__=='__main__':
    root=tk.Tk();App(root);root.update();time.sleep(.5);root.update()
    try:
        capture(root,'preview.png')
        from unittest.mock import patch
        from web_access import Access, WebAccessDialog
        sample=Access('Patio Lights','38:2b:78:00:00:01','patio-lights-000001','http://192.0.2.20/','synthetic-preview-password-00000')
        with patch('web_access.load_access',return_value=sample):
            dialog=WebAccessDialog(root,'synthetic-kit')
        dialog.window.update();time.sleep(.3);dialog.window.update()
        capture(dialog.window,'web-access-preview.png')
        dialog.close()
        from plug_library_ui import SavedPlugsDialog
        from saved_plugs import Summary
        class PreviewStore:
            skipped=0
            def list(self):
                return [Summary('Patio Lights','38:2b:78:00:00:01','patio-lights-000001','http://192.0.2.20/','admin'),
                        Summary('Desk Lamp','38:2b:78:00:00:02','desk-lamp-000002','http://192.0.2.21/','admin')]
        library=SavedPlugsDialog(root,PreviewStore())
        library.tree.selection_set('38:2b:78:00:00:01');library.selection_changed()
        library.window.update();time.sleep(.3);library.window.update()
        capture(library.window,'saved-plugs-preview.png')
        library.window.destroy()
    finally:root.destroy()
