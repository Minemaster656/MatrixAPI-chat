let SessionLoad = 1
let s:so_save = &g:so | let s:siso_save = &g:siso | setg so=0 siso=0 | setl so=-1 siso=-1
let v:this_session=expand("<sfile>:p")
doautoall SessionLoadPre
silent only
silent tabonly
cd ~/dev/MatrixAPI
if expand('%') == '' && !&modified && line('$') <= 1 && getline(1) == ''
  let s:wipebuf = bufnr('%')
endif
let s:shortmess_save = &shortmess
set shortmess+=aoO
badd +45 ~/dev/MatrixAPI/main.py
badd +29 ~/dev/MatrixAPI/templates/index.html
badd +60 ~/dev/MatrixAPI/static/js/chat.js
badd +41 ~/dev/MatrixAPI/static/css/style.css
badd +309 term://~/dev/MatrixAPI//119952:/usr/bin/zsh
argglobal
%argdel
edit ~/dev/MatrixAPI/static/css/style.css
wincmd t
let s:save_winminheight = &winminheight
let s:save_winminwidth = &winminwidth
set winminheight=0
set winheight=1
set winminwidth=0
set winwidth=1
argglobal
balt ~/dev/MatrixAPI/main.py
setlocal foldmethod=manual
setlocal foldexpr=0
setlocal foldmarker={{{,}}}
setlocal foldignore=#
setlocal foldlevel=99
setlocal foldminlines=1
setlocal foldnestmax=20
setlocal foldenable
silent! normal! zE
sil! 1,2fold
sil! 5,16fold
sil! 19,27fold
sil! 30,35fold
sil! 38,40fold
sil! 43,47fold
sil! 49,51fold
sil! 53,55fold
sil! 58,63fold
sil! 66,71fold
sil! 74,77fold
sil! 79,83fold
sil! 86,90fold
sil! 93,98fold
sil! 101,108fold
sil! 110,111fold
let &fdl = &fdl
let s:l = 41 - ((40 * winheight(0) + 20) / 41)
if s:l < 1 | let s:l = 1 | endif
keepjumps exe s:l
normal! zt
keepjumps 41
normal! 0
tabnext 1
if exists('s:wipebuf') && len(win_findbuf(s:wipebuf)) == 0 && getbufvar(s:wipebuf, '&buftype') isnot# 'terminal'
  silent exe 'bwipe ' . s:wipebuf
endif
unlet! s:wipebuf
set winheight=1 winwidth=20
let &shortmess = s:shortmess_save
let &winminheight = s:save_winminheight
let &winminwidth = s:save_winminwidth
let s:sx = expand("<sfile>:p:r")."x.vim"
if filereadable(s:sx)
  exe "source " . fnameescape(s:sx)
endif
let &g:so = s:so_save | let &g:siso = s:siso_save
nohlsearch
doautoall SessionLoadPost
unlet SessionLoad
" vim: set ft=vim :
