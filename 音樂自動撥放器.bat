<# :
@echo off
chcp 65001 >nul
title MP3 專業播放器控制台
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-Expression (Get-Content '%~f0' -Raw) } catch { Write-Host $_.Exception.ToString() -ForegroundColor Red; Read-Host '按 Enter 鍵關閉' }"
if %errorlevel% neq 0 (
    echo.
    echo 程式執行異常，請查看上方訊息。
    pause
)
exit /b
#>

Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase

# 1. 控制台日誌紀錄器 (Console Log)
function Write-Log {
    param([string]$message, [string]$color = "Cyan")
    $time = (Get-Date).ToString("HH:mm:ss")
    Write-Host "[$time] $message" -ForegroundColor $color
}

# 2. 安全掃描同目錄下的 MP3 檔案
$folderPath = (Get-Location).Path
$rawFiles = Get-ChildItem -LiteralPath $folderPath -Filter "*.mp3" -ErrorAction SilentlyContinue

Clear-Host
Write-Host "==========================================================================" -ForegroundColor Cyan
Write-Host "                🎵 Windows 11 MP3 專業播放器 (穩定修正版) 🎵" -ForegroundColor Yellow
Write-Host "==========================================================================" -ForegroundColor Cyan
Write-Log "正在掃描資料夾: $folderPath" "DarkGray"

if ($null -eq $rawFiles -or $rawFiles.Count -eq 0) {
    Write-Log "❌ 錯誤：此資料夾內沒有找到任何 .mp3 檔案！" "Red"
    [System.Windows.MessageBox]::Show("目前資料夾內沒有找到 .mp3 檔案！", "錯誤提示", [System.Windows.MessageBoxButton]::OK, [System.Windows.MessageBoxImage]::Warning)
    exit
}

Write-Log "✅ 成功找到 $($rawFiles.Count) 首 MP3 音樂檔案！" "Green"

# 3. 啟動前的設定選單視窗 (Startup Dialog)
[xml]$configXaml = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="音樂播放器 - 初始模式設定" Height="340" Width="420" WindowStartupLocation="CenterScreen" ResizeMode="NoResize" Background="#11111B" Topmost="True">
    <Grid Margin="20">
        <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="*"/>
        </Grid.RowDefinitions>

        <StackPanel Margin="0,0,0,15" HorizontalAlignment="Center">
            <TextBlock Text="🎵 請選擇播放初始模式" Foreground="#89B4FA" FontSize="18" FontWeight="Bold" HorizontalAlignment="Center"/>
            <TextBlock Text="設定完成後將自動開啟播放介面" Foreground="#A6ADC8" FontSize="12" Margin="0,5,0,0" HorizontalAlignment="Center"/>
        </StackPanel>

        <GroupBox Header="播放順序" Foreground="#CDD6F4" Grid.Row="1" Margin="0,0,0,12" Padding="10">
            <StackPanel Orientation="Horizontal" HorizontalAlignment="Center">
                <RadioButton Name="rbSequential" Content="順序播放" Foreground="#CDD6F4" IsChecked="True" Margin="15,0" Cursor="Hand"/>
                <RadioButton Name="rbShuffle" Content="隨機播放 (Shuffle)" Foreground="#CDD6F4" Margin="15,0" Cursor="Hand"/>
            </StackPanel>
        </GroupBox>

        <GroupBox Header="循環模式" Foreground="#CDD6F4" Grid.Row="2" Margin="0,0,0,15" Padding="10">
            <StackPanel Orientation="Horizontal" HorizontalAlignment="Center">
                <RadioButton Name="rbLoopAll" Content="全部循環" Foreground="#CDD6F4" IsChecked="True" Margin="10,0" Cursor="Hand"/>
                <RadioButton Name="rbLoopOne" Content="單曲循環" Foreground="#CDD6F4" Margin="10,0" Cursor="Hand"/>
                <RadioButton Name="rbNoLoop" Content="播放一次停止" Foreground="#CDD6F4" Margin="10,0" Cursor="Hand"/>
            </StackPanel>
        </GroupBox>

        <Button Name="btnStart" Content="🚀 開始播放音樂" Grid.Row="3" Height="40" Background="#89B4FA" Foreground="#11111B" FontWeight="Bold" FontSize="15" BorderThickness="0" Cursor="Hand"/>
    </Grid>
</Window>
"@

$cfgReader = (New-Object System.Xml.XmlNodeReader $configXaml)
$cfgWindow = [System.Windows.Markup.XamlReader]::Load($cfgReader)

$rbSequential = $cfgWindow.FindName("rbSequential")
$rbShuffle = $cfgWindow.FindName("rbShuffle")
$rbLoopAll = $cfgWindow.FindName("rbLoopAll")
$rbLoopOne = $cfgWindow.FindName("rbLoopOne")
$rbNoLoop = $cfgWindow.FindName("rbNoLoop")
$btnStart = $cfgWindow.FindName("btnStart")

$script:initShuffle = $false
$script:initLoopMode = "All"

$btnStart.Add_Click({
    $script:initShuffle = [bool]$rbShuffle.IsChecked
    if ([bool]$rbLoopAll.IsChecked) { $script:initLoopMode = "All" }
    elseif ([bool]$rbLoopOne.IsChecked) { $script:initLoopMode = "One" }
    else { $script:initLoopMode = "None" }
    $cfgWindow.DialogResult = $true
})

$res = $cfgWindow.ShowDialog()
if (-not $res) {
    Write-Log "使用者取消模式選擇，程式結束。" "Yellow"
    exit
}

Write-Log "⚙️ 【初始設定完成】 模式: $(if($script:initShuffle){'隨機播放'}else{'順序播放'}) | 循環: $script:initLoopMode" "Yellow"
Write-Log "--------------------------------------------------------------------------" "Gray"

# 4. 主播放器 GUI 介面
[xml]$mainXaml = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="MP3 專業播放器" Height="520" Width="680" WindowStartupLocation="CenterScreen" Background="#181825">
    <Grid Margin="15">
        <Grid.ColumnDefinitions>
            <ColumnDefinition Width="2.2*"/>
            <ColumnDefinition Width="1.8*"/>
        </Grid.ColumnDefinitions>

        <!-- 左側：主播放控制區 -->
        <Grid Grid.Column="0" Margin="0,0,15,0">
            <Grid.RowDefinitions>
                <RowDefinition Height="Auto"/>
                <RowDefinition Height="Auto"/>
                <RowDefinition Height="Auto"/>
                <RowDefinition Height="Auto"/>
                <RowDefinition Height="Auto"/>
                <RowDefinition Height="Auto"/>
                <RowDefinition Height="Auto"/>
                <RowDefinition Height="*"/>
            </Grid.RowDefinitions>

            <TextBlock Text="正在播放：" Foreground="#A6ADC8" FontSize="12"/>
            <TextBlock Name="txtTitle" Grid.Row="1" Text="載入中..." Foreground="#CDD6F4" FontSize="16" FontWeight="Bold" TextTrimming="CharacterEllipsis" Margin="0,2,0,5" Height="26"/>

            <StackPanel Grid.Row="2" Orientation="Horizontal" Margin="0,0,0,15">
                <TextBlock Text="⏭ 下一首： " Foreground="#89B4FA" FontSize="12" FontWeight="Bold"/>
                <TextBlock Name="txtNextTitle" Text="無" Foreground="#BAC2DE" FontSize="12" TextTrimming="CharacterEllipsis" Width="240"/>
            </StackPanel>

            <Slider Name="sliderProgress" Grid.Row="3" Height="22" Minimum="0" Maximum="100" Margin="0,0,0,2" Cursor="Hand"/>

            <Grid Grid.Row="4" Margin="0,0,0,15">
                <TextBlock Name="txtCurrentTime" Text="00:00" Foreground="#A6ADC8" HorizontalAlignment="Left" FontSize="12"/>
                <TextBlock Name="txtTotalTime" Text="00:00" Foreground="#A6ADC8" HorizontalAlignment="Right" FontSize="12"/>
            </Grid>

            <StackPanel Grid.Row="5" Orientation="Horizontal" HorizontalAlignment="Center" Margin="0,0,0,15">
                <Button Name="btnPrev" Content="⏮ 上一首" Width="85" Height="34" Margin="4,0" Background="#313244" Foreground="#CDD6F4" BorderThickness="0" FontSize="13" Cursor="Hand"/>
                <Button Name="btnPlayPause" Content="⏸ 暫停" Width="95" Height="34" Margin="4,0" Background="#89B4FA" Foreground="#11111B" FontWeight="Bold" FontSize="13" BorderThickness="0" Cursor="Hand"/>
                <Button Name="btnNext" Content="⏭ 下一首" Width="85" Height="34" Margin="4,0" Background="#313244" Foreground="#CDD6F4" BorderThickness="0" FontSize="13" Cursor="Hand"/>
            </StackPanel>

            <Grid Grid.Row="6" Margin="0,0,0,15">
                <Grid.ColumnDefinitions>
                    <ColumnDefinition Width="Auto"/>
                    <ColumnDefinition Width="*"/>
                    <ColumnDefinition Width="Auto"/>
                </Grid.ColumnDefinitions>
                <Button Name="btnMute" Content="🔊" Width="30" Height="26" Background="#313244" Foreground="#CDD6F4" BorderThickness="0" Cursor="Hand"/>
                <Slider Name="sliderVolume" Grid.Column="1" VerticalAlignment="Center" Minimum="0" Maximum="100" Value="80" Margin="8,0" Cursor="Hand"/>
                <TextBlock Name="txtVolume" Grid.Column="2" Text="80%" Foreground="#A6ADC8" VerticalAlignment="Center" Width="35" TextAlignment="Right" FontSize="12"/>
            </Grid>

            <Grid Grid.Row="7" VerticalAlignment="Bottom">
                <StackPanel Orientation="Horizontal">
                    <TextBlock Text="播放速度：" Foreground="#A6ADC8" VerticalAlignment="Center" FontSize="12"/>
                    <ComboBox Name="cmbSpeed" Width="95" Height="26" Background="#313244" Foreground="#11111B" FontSize="12" Cursor="Hand">
                        <ComboBoxItem Content="0.75x"/>
                        <ComboBoxItem Content="1.0x (正常)" IsSelected="True"/>
                        <ComboBoxItem Content="1.25x"/>
                        <ComboBoxItem Content="1.5x"/>
                        <ComboBoxItem Content="2.0x"/>
                    </ComboBox>
                </StackPanel>
            </Grid>
        </Grid>

        <!-- 右側：播放清單與模式切換 -->
        <Grid Grid.Column="1">
            <Grid.RowDefinitions>
                <RowDefinition Height="Auto"/>
                <RowDefinition Height="*"/>
                <RowDefinition Height="Auto"/>
            </Grid.RowDefinitions>

            <TextBlock Text="📋 播放佇列 (雙擊歌曲直接切換)" Foreground="#CDD6F4" FontSize="13" FontWeight="Bold" Margin="0,0,0,8"/>

            <ListBox Name="lstPlaylist" Grid.Row="1" Background="#11111B" Foreground="#CDD6F4" BorderThickness="1" BorderBrush="#313244" Margin="0,0,0,10" DisplayMemberPath="Name" Cursor="Hand"/>

            <!-- 實時切換模式區域 (使用 Border 提供內距) -->
            <Border Grid.Row="2" Background="#1E1E2E" Padding="10" CornerRadius="4">
                <StackPanel>
                    <CheckBox Name="chkShuffle" Content="🔀 隨機播放" Foreground="#CDD6F4" Margin="0,0,0,8" Cursor="Hand"/>
                    <StackPanel Orientation="Horizontal">
                        <TextBlock Text="🔁 循環：" Foreground="#CDD6F4" VerticalAlignment="Center" FontSize="12" Margin="0,0,5,0"/>
                        <ComboBox Name="cmbLoop" Width="120" Height="26" Background="#313244" Foreground="#11111B" FontSize="12" Cursor="Hand">
                            <ComboBoxItem Content="全部循環" IsSelected="True"/>
                            <ComboBoxItem Content="單曲循環"/>
                            <ComboBoxItem Content="不循環"/>
                        </ComboBox>
                    </StackPanel>
                </StackPanel>
            </Border>
        </Grid>
    </Grid>
</Window>
"@

$mainReader = (New-Object System.Xml.XmlNodeReader $mainXaml)
$mainWindow = [System.Windows.Markup.XamlReader]::Load($mainReader)

$txtTitle = $mainWindow.FindName("txtTitle")
$txtNextTitle = $mainWindow.FindName("txtNextTitle")
$sliderProgress = $mainWindow.FindName("sliderProgress")
$txtCurrentTime = $mainWindow.FindName("txtCurrentTime")
$txtTotalTime = $mainWindow.FindName("txtTotalTime")
$btnPrev = $mainWindow.FindName("btnPrev")
$btnPlayPause = $mainWindow.FindName("btnPlayPause")
$btnNext = $mainWindow.FindName("btnNext")
$btnMute = $mainWindow.FindName("btnMute")
$sliderVolume = $mainWindow.FindName("sliderVolume")
$txtVolume = $mainWindow.FindName("txtVolume")
$cmbSpeed = $mainWindow.FindName("cmbSpeed")
$lstPlaylist = $mainWindow.FindName("lstPlaylist")
$chkShuffle = $mainWindow.FindName("chkShuffle")
$cmbLoop = $mainWindow.FindName("cmbLoop")

$chkShuffle.IsChecked = $script:initShuffle
if ($script:initLoopMode -eq "All") { $cmbLoop.SelectedIndex = 0 }
elseif ($script:initLoopMode -eq "One") { $cmbLoop.SelectedIndex = 1 }
else { $cmbLoop.SelectedIndex = 2 }

$player = New-Object System.Windows.Media.MediaPlayer
$script:currentIndex = 0
$script:isPlaying = $false
$script:isUserPaused = $false
$script:isDragging = $false
$script:isMuted = $false
$script:previousVolume = 80
$script:playedCount = 0
$script:playList = [System.Collections.Generic.List[System.IO.FileInfo]]::new()

# 媒體開啟失敗處理
$player.add_MediaFailed({
    param($sender, $e)
    Write-Log "⚠️ 媒體開啟失敗: $($e.ErrorException.Message)" "Red"
    Start-Sleep -Seconds 1
    $script:currentIndex++
    Play-Current
})

function Build-Playlist {
    $script:playList.Clear()
    $lstPlaylist.Items.Clear()
    
    if ($chkShuffle.IsChecked) {
        $shuffled = $rawFiles | Get-Random -Count $rawFiles.Count
        foreach ($f in $shuffled) { $null = $script:playList.Add($f); $null = $lstPlaylist.Items.Add($f) }
    } else {
        $sorted = $rawFiles | Sort-Object Name
        foreach ($f in $sorted) { $null = $script:playList.Add($f); $null = $lstPlaylist.Items.Add($f) }
    }
}

Build-Playlist

function Get-NextSongName {
    if ($script:playList.Count -eq 0) { return "無" }
    
    $loopType = $cmbLoop.SelectedIndex
    if ($loopType -eq 1) {
        return $script:playList[$script:currentIndex].Name + " (單曲重複)"
    }
    
    $nextIdx = $script:currentIndex + 1
    if ($nextIdx -ge $script:playList.Count) {
        if ($loopType -eq 0) {
            return $script:playList[0].Name + " (循環回到第一首)"
        } else {
            return "無（佇列播放結束）"
        }
    }
    return $script:playList[$nextIdx].Name
}

function Play-Current {
    if ($script:playList.Count -eq 0) { return }
    if ($script:currentIndex -lt 0) { $script:currentIndex = 0 }
    
    if ($script:currentIndex -ge $script:playList.Count) {
        $loopType = $cmbLoop.SelectedIndex
        if ($loopType -eq 0) {
            Write-Log "🔁 清單播放完畢，重新開頭循環播放..." "DarkYellow"
            Build-Playlist
            $script:currentIndex = 0
        } else {
            $txtTitle.Text = "所有歌曲已播放完畢！"
            $txtNextTitle.Text = "無"
            $player.Close()
            $script:isPlaying = $false
            $btnPlayPause.Content = "▶ 播放"
            Write-Log "🎉 所有歌曲已全部播放完畢！累計播放了 $script:playedCount 首音樂。" "Green"
            return
        }
    }

    $file = $script:playList[$script:currentIndex]
    $script:playedCount++
    
    Write-Log "▶️ 正在播放 [$($script:currentIndex + 1)/$($script:playList.Count)]: $($file.Name)" "Cyan"
    
    $txtTitle.Text = "[$($script:currentIndex + 1)/$($script:playList.Count)] $($file.Name)"
    $lstPlaylist.SelectedIndex = $script:currentIndex
    $txtNextTitle.Text = Get-NextSongName
    
    $fileUri = [System.Uri]::new($file.FullName)
    $player.Open($fileUri)
    $player.Volume = $sliderVolume.Value / 100.0
    $player.Play()
    $script:isPlaying = $true
    $script:isUserPaused = $false
    $btnPlayPause.Content = "⏸ 暫停"
}

$timer = New-Object System.Windows.Threading.DispatcherTimer
$timer.Interval = [TimeSpan]::FromMilliseconds(300)
$timer.Add_Tick({
    try {
        if (-not $script:isDragging -and $script:isPlaying -and $player.NaturalDuration.HasTimeSpan) {
            $pos = $player.Position
            $dur = $player.NaturalDuration.TimeSpan
            
            if ($dur.TotalMilliseconds -gt 0) {
                $sliderProgress.Value = ($pos.TotalMilliseconds / $dur.TotalMilliseconds) * 100
            }
            $txtCurrentTime.Text = $pos.ToString("mm\:ss")
            $txtTotalTime.Text = $dur.ToString("mm\:ss")
            
            if ($pos -ge $dur) {
                Write-Log "⏱️ 歌曲播放完畢: $($script:playList[$script:currentIndex].Name)" "DarkGray"
                $loopType = $cmbLoop.SelectedIndex
                if ($loopType -eq 1) {
                    Play-Current
                } else {
                    $script:currentIndex++
                    Play-Current
                }
            }
        }
    } catch { }
})
$timer.Start()

$sliderProgress.Add_PreviewMouseDown({ $script:isDragging = $true })
$sliderProgress.Add_PreviewMouseUp({
    if ($player.NaturalDuration.HasTimeSpan) {
        $durMs = $player.NaturalDuration.TimeSpan.TotalMilliseconds
        $newPosMs = ($sliderProgress.Value / 100.0) * $durMs
        $player.Position = [TimeSpan]::FromMilliseconds($newPosMs)
        Write-Log "⏩ 快轉/倒帶至: $($player.Position.ToString('mm\:ss'))" "DarkCyan"
    }
    $script:isDragging = $false
})

$btnPlayPause.Add_Click({
    if (-not $script:isPlaying -and $script:isUserPaused) {
        $player.Play()
        $script:isPlaying = $true
        $script:isUserPaused = $false
        $btnPlayPause.Content = "⏸ 暫停"
        Write-Log "▶ 恢復播放" "Green"
    } elseif ($script:isPlaying) {
        $player.Pause()
        $script:isPlaying = $false
        $script:isUserPaused = $true
        $btnPlayPause.Content = "▶ 播放"
        Write-Log "⏸ 暫停播放" "Yellow"
    } else {
        Play-Current
    }
})

$btnNext.Add_Click({
    Write-Log "⏭ 手動切換至下一首" "DarkYellow"
    $script:currentIndex++
    Play-Current
})

$btnPrev.Add_Click({
    Write-Log "⏮ 手動切換至上一首" "DarkYellow"
    $script:currentIndex--
    if ($script:currentIndex -lt 0) { $script:currentIndex = 0 }
    Play-Current
})

$sliderVolume.Add_ValueChanged({
    $val = [int]$sliderVolume.Value
    $txtVolume.Text = "$val%"
    $player.Volume = $val / 100.0
})

$btnMute.Add_Click({
    if ($script:isMuted) {
        $sliderVolume.Value = $script:previousVolume
        $btnMute.Content = "🔊"
        $script:isMuted = $false
        Write-Log "🔊 解除靜音 (音量: $script:previousVolume%)" "Gray"
    } else {
        $script:previousVolume = $sliderVolume.Value
        $sliderVolume.Value = 0
        $btnMute.Content = "🔇"
        $script:isMuted = $true
        Write-Log "🔇 已切換為靜音" "Gray"
    }
})

$cmbSpeed.Add_SelectionChanged({
    if ($null -ne $cmbSpeed.SelectedItem) {
        $speedStr = $cmbSpeed.SelectedItem.Content.ToString()
        $speed = 1.0
        if ($speedStr -match '0.75') { $speed = 0.75 }
        elseif ($speedStr -match '1.25') { $speed = 1.25 }
        elseif ($speedStr -match '1.5') { $speed = 1.5 }
        elseif ($speedStr -match '2.0') { $speed = 2.0 }
        
        $player.SpeedRatio = $speed
        Write-Log "⚡ 播放速度調整為: ${speed}x" "Magenta"
    }
})

$lstPlaylist.Add_MouseDoubleClick({
    if ($lstPlaylist.SelectedIndex -ge 0) {
        $script:currentIndex = $lstPlaylist.SelectedIndex
        Write-Log "👆 使用者在清單雙擊點選歌曲: $($script:playList[$script:currentIndex].Name)" "DarkMagenta"
        Play-Current
    }
})

$chkShuffle.Add_Click({
    Write-Log "🔀 切換隨機模式 -> $(if($chkShuffle.IsChecked){'隨機'}else{'順序'})" "Yellow"
    Build-Playlist
    $txtNextTitle.Text = Get-NextSongName
})

$cmbLoop.Add_SelectionChanged({
    $txtNextTitle.Text = Get-NextSongName
    if ($null -ne $cmbLoop.SelectedItem) {
        Write-Log "🔁 循環模式變更為: $($cmbLoop.SelectedItem.Content)" "Yellow"
    }
})

$mainWindow.Add_Closed({
    $timer.Stop()
    $player.Close()
    Write-Log "👋 播放器已關閉，感謝使用！" "Cyan"
})

Play-Current
$mainWindow.ShowDialog() | Out-Null
